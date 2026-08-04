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
import { useJobStream } from '@/hooks/useJobStream';

export default function App() {
  // 全局建立一次 SSE 连接
  useJobStream();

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
        <Route path="jobs" element={<JobsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
