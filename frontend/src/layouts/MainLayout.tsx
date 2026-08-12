import { Layout, Menu } from 'antd';
import { Link, Outlet, useLocation } from 'react-router-dom';
import {
  DashboardOutlined,
  CustomerServiceOutlined,
  PictureOutlined,
  AppstoreOutlined,
  PlaySquareOutlined,
  FundProjectionScreenOutlined,
  ThunderboltOutlined,
  CloudSyncOutlined,
  RobotOutlined,
  CloudUploadOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { JobIndicator } from '@/components/JobIndicator';

const { Header, Sider, Content } = Layout;

const menuItems = [
  { key: '/', icon: <DashboardOutlined />, label: <Link to="/">概览</Link> },
  {
    key: '/songs',
    icon: <CustomerServiceOutlined />,
    label: <Link to="/songs">曲库</Link>,
  },
  {
    key: '/wallpapers',
    icon: <PictureOutlined />,
    label: <Link to="/wallpapers">素材库</Link>,
  },
  {
    key: '/templates',
    icon: <AppstoreOutlined />,
    label: <Link to="/templates">模板</Link>,
  },
  {
    key: '/clips',
    icon: <PlaySquareOutlined />,
    label: <Link to="/clips">片段</Link>,
  },
  {
    key: '/mix',
    icon: <FundProjectionScreenOutlined />,
    label: <Link to="/mix">混排</Link>,
  },
  {
    key: '/pipelines',
    icon: <ThunderboltOutlined />,
    label: <Link to="/pipelines">流水线</Link>,
  },
  {
    key: '/agent',
    icon: <RobotOutlined />,
    label: <Link to="/agent">AI导演</Link>,
  },
  {
    key: '/publish',
    icon: <CloudUploadOutlined />,
    label: <Link to="/publish">发布</Link>,
  },
  {
    key: '/jobs',
    icon: <CloudSyncOutlined />,
    label: <Link to="/jobs">任务</Link>,
  },
  {
    key: '/settings',
    icon: <SettingOutlined />,
    label: <Link to="/settings">设置</Link>,
  },
];

export default function MainLayout() {
  const location = useLocation();
  const selected =
    menuItems.find((m) => m.key !== '/' && location.pathname.startsWith(m.key))?.key ??
    '/';

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider theme="light" width={200} breakpoint="lg" collapsedWidth={0}>
        <div
          style={{
            height: 56,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontWeight: 700,
            color: '#5b6cff',
            fontSize: 16,
          }}
        >
          SmartMixroll
        </div>
        <Menu mode="inline" selectedKeys={[selected]} items={menuItems} />
      </Sider>
      <Layout>
        <Header
          style={{
            background: '#fff',
            padding: '0 24px',
            display: 'flex',
            justifyContent: 'flex-end',
            alignItems: 'center',
            borderBottom: '1px solid #f0f0f0',
          }}
        >
          <JobIndicator />
        </Header>
        <Content style={{ overflow: 'auto' }}>
          <div className="page-container">
            <div className="compliance-banner">
              ⚠️ 本工具仅供个人学习与本地使用。音乐/素材版权归原权利人所有，
              公开分发生成的视频前请务必取得相应版权授权。
            </div>
            <Outlet />
          </div>
        </Content>
      </Layout>
    </Layout>
  );
}
