// 通用刷新按钮：失效指定 react-query key 并显示短暂 loading。
// 各列表页工具栏复用，避免每处重写。
import { useState } from 'react';
import { Button } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useQueryClient } from '@tanstack/react-query';

interface Props {
  /** 失效的 query key 数组（支持多个，如 [['mix'], ['mix','detail']]） */
  queryKeys: string[][];
  label?: string;
  size?: 'small' | 'middle' | 'large';
}

export function RefreshButton({ queryKeys, label = '刷新', size }: Props) {
  const qc = useQueryClient();
  const [loading, setLoading] = useState(false);

  const onClick = async () => {
    setLoading(true);
    await Promise.all(queryKeys.map((k) => qc.invalidateQueries({ queryKey: k })));
    // invalidate 触发的重新获取通常很快，给个短暂 loading 反馈
    setTimeout(() => setLoading(false), 450);
  };

  return (
    <Button
      icon={<ReloadOutlined />}
      onClick={onClick}
      loading={loading}
      size={size}
    >
      {label}
    </Button>
  );
}
