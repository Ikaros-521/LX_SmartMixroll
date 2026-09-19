// Axios 客户端。开发期走 vite proxy /api -> http://127.0.0.1:8000
import axios from 'axios';

export const api = axios.create({
  baseURL: '/api/v1',
  timeout: 30000,
});

// 统一错误提示
api.interceptors.response.use(
  (res) => res,
  (err) => {
    const msg = err?.response?.data?.detail || err?.message || '请求失败';
    return Promise.reject(new Error(msg));
  }
);

export const JOB_TYPE_LABEL: Record<string, string> = {
  crawl_song: '爬取音乐',
  download_songs: '下载音乐',
  crawl_wallpaper: '爬取素材',
  download_wallpapers: '下载素材',
  render_clip: '合成片段',
  render_mix: '混排拼接',
  llm_auto_mix: 'AI 自动混排',
  pipeline: '流水线',
  agent: 'AI导演',
  generate_publish_info: '生成发布信息',
  generate_cover: '生成封面',
  publish: '视频发布',
};

export const STATUS_LABEL: Record<string, string> = {
  pending: '排队中',
  running: '运行中',
  success: '成功',
  failed: '失败',
  interrupted: '中断',
  canceled: '已取消',
};

export const STATUS_COLOR: Record<string, string> = {
  pending: 'default',
  running: 'processing',
  success: 'success',
  failed: 'error',
  interrupted: 'warning',
  canceled: 'default',
};
