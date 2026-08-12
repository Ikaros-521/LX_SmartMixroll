"""发布任务 worker 子进程入口。

被主进程的 runner 用独立子进程拉起：
    python -m app.services.publish.bili_worker --publisher-worker <task.json 绝对路径>
    python -m app.services.publish.bili_worker --publisher-login <platform> <account>

职责：
1. 读 task.json（PublishTaskPayload）
2. 校验视频文件与各账号 cookie
3. 串行执行各平台 publish()
4. 每步通过 _progress.emit_progress 向 stdout 输出进度
5. 全部完成写 result.json（含每平台结果）
6. 进程退出码：0=全部成功，1=部分失败，2=全部失败，3=参数/校验错误

崩溃隔离：本进程崩溃不影响主服务（uvicorn）。主进程通过 stdout/returncode 感知。

注意：子进程 cwd 必须是 backend/ 根目录，以便 `import app.*` 生效
（由 runner 在 create_subprocess_exec 时通过 cwd 参数保证）。
"""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

from app.services.publish.browser import generic as generic_publisher
from app.services.publish.browser._progress import emit_error, emit_log, emit_progress
from app.services.publish.browser.types import (
    PublishResult,
    PublishTaskPayload,
    TaskItemResult,
    is_implemented_platform,
)


def asyncio_run(coro):
    """兼容 Python 3.10+ 的 asyncio.run 包装。"""
    import asyncio
    return asyncio.run(coro)


def _run_login(platform: str, account: str) -> int:
    """登录子模式：--publisher-login <platform> <account>。"""
    # 登录 worker 由 runner 直接拉起（不经 task.json），超时通过环境变量传入
    timeouts = {}
    raw = os.environ.get("PUBLISH_TIMEOUTS_JSON", "")
    if raw:
        try:
            timeouts = json.loads(raw)
        except Exception:
            timeouts = {}
    try:
        ok = asyncio_run(generic_publisher.login(platform, account, timeouts=timeouts or None))
        return 0 if ok else 1
    except Exception:
        emit_error(f"登录异常:\n{traceback.format_exc()}")
        return 2


def main(task_json_path: str) -> int:
    """发布任务主入口。读 task.json → 执行 → 写 result.json。"""
    result_dir = Path(task_json_path).parent

    try:
        payload = PublishTaskPayload.from_dict(
            json.loads(Path(task_json_path).read_text(encoding="utf-8"))
        )
    except Exception as exc:
        emit_error(f"读取 task.json 失败: {exc}")
        return 3

    emit_log(f"=== 发布任务开始 task_id={payload.task_id} ===")
    emit_log(f"视频: {payload.video_path}")
    emit_log(f"目标平台: {[it.platform for it in payload.items]}")
    emit_log(f"浏览器模式: {'无头（后台）' if payload.headless else '有头（显示窗口，便于排查）'}")
    if payload.timeouts:
        emit_log(f"超时配置: {payload.timeouts}")

    # 把 headless 写入环境变量，供 generic.py 读取
    os.environ["PUBLISH_HEADLESS"] = "true" if payload.headless else "false"

    # 视频文件校验
    if not Path(payload.video_path).is_file():
        emit_error(f"视频文件不存在: {payload.video_path}")
        _write_result(result_dir, payload.task_id, "failed", [
            TaskItemResult(platform="all", status="failed", message=f"视频文件不存在: {payload.video_path}")
        ])
        return 2

    results: list[TaskItemResult] = []
    total = len(payload.items)
    for idx, item in enumerate(payload.items):
        platform = item.platform
        emit_log(f"\n--- [{idx + 1}/{total}] 平台: {platform} 账号: {item.account} ---")

        if not is_implemented_platform(platform):
            emit_progress(platform=platform, account=item.account, step="", status="skipped", pct=0,
                          message=f"平台 {platform} 暂未实现，跳过")
            results.append(TaskItemResult(
                platform=platform, account=item.account, status="skipped",
                message=f"平台 {platform} 暂未实现",
            ))
            continue

        emit_progress(platform=platform, account=item.account, step="start", status="running", pct=0,
                      message=f"[{idx + 1}/{total}] 开始发布")

        try:
            r = asyncio_run(generic_publisher.publish(item, payload.video_path, timeouts=payload.timeouts))
            results.append(r)
        except Exception as exc:
            emit_error(f"平台 {platform} 执行异常:\n{traceback.format_exc()}")
            results.append(TaskItemResult(
                platform=platform, account=item.account, status="failed",
                message=f"执行异常: {exc}",
            ))

    # 汇总状态
    n_success = sum(1 for r in results if r.status == "success")
    n_failed = sum(1 for r in results if r.status == "failed")
    if n_success == len(results):
        overall = "succeeded"
        exit_code = 0
    elif n_failed == len(results):
        overall = "failed"
        exit_code = 2
    else:
        overall = "partial"
        exit_code = 1

    emit_log(f"\n=== 任务结束 overall={overall} 成功 {n_success} 失败 {n_failed} ===")
    _write_result(result_dir, payload.task_id, overall, results)
    return exit_code


def _write_result(result_dir: Path, task_id: str, status: str, items: list[TaskItemResult]) -> None:
    """写 result.json 到 task.json 同目录。"""
    result = PublishResult(task_id=task_id, status=status, items=items)
    result_path = result_dir / f"result_{task_id}.json"
    try:
        result_path.write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        emit_log(f"结果已写入: {result_path}")
    except Exception as exc:
        emit_error(f"写 result.json 失败: {exc}")


def entry() -> int:
    """统一入口：根据 argv[1] 分发 login / publish 模式。

    调用约定：
        --publisher-login  <platform> <account>     登录子模式
        --publisher-worker <task.json>              发布子模式
    """
    if len(sys.argv) < 3:
        emit_error(f"参数不足: {sys.argv}")
        return 3

    mode = sys.argv[1]
    if mode == "--publisher-login":
        if len(sys.argv) < 4:
            emit_error("登录模式需要 platform 和 account 参数")
            return 3
        return _run_login(sys.argv[2], sys.argv[3])
    elif mode == "--publisher-worker":
        return main(sys.argv[2])
    else:
        emit_error(f"未知子进程模式: {mode}")
        return 3


if __name__ == "__main__":
    sys.exit(entry())
