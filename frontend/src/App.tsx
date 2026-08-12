import { Routes, Route, Navigate } from 'react-router-dom';
import MainLayout from '@/layouts/MainLayout';
import SongsPage from '@/pages/SongsPage';
import WallpapersPage from '@/pages/WallpapersPage';
import TemplatesPage from '@/pages/TemplatesPage';
import ClipsPage from '@/pages/ClipsPage';
import MixPage from '@/pages/MixPage';
import PipelinesPage from '@/pages/PipelinesPage';
import JobsPage from '@/pages/JobsPage';
import DashboardPage from '@/pages/DashboardPage';
import AgentPage from '@/pages/AgentPage';
import PublishPage from '@/pages/PublishPage';
import SettingsPage from '@/pages/SettingsPage';
import { useJobStream } from '@/hooks/useJobStream';
import { useJobDoneInvalidator } from '@/hooks/useJobDoneInvalidator';
import { useAgentStream } from '@/hooks/useAgentStream';

export default function App() {
  // 全局建立一次 SSE 连接（任务进度 + Agent 会话流）
  // Agent 流必须全局挂载：否则切页时 AgentPage unmount 会断流
  useJobStream();
  useJobDoneInvalidator();
  useAgentStream();

  return (
    <Routes>
      <Route element={<MainLayout />}>
        <Route index element={<DashboardPage />} />
        <Route path="songs" element={<SongsPage />} />
        <Route path="wallpapers" element={<WallpapersPage />} />
        <Route path="templates" element={<TemplatesPage />} />
        <Route path="clips" element={<ClipsPage />} />
        <Route path="mix" element={<MixPage />} />
        <Route path="pipelines" element={<PipelinesPage />} />
        <Route path="agent" element={<AgentPage />} />
        <Route path="publish" element={<PublishPage />} />
        <Route path="jobs" element={<JobsPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
