// 后端 API 对应的类型定义

export interface SongMeta {
  source: string;
  source_id: string;
  title: string;
  artist: string | null;
  album: string | null;
  duration: number | null;
  cover_url: string | null;
  heat: number;
  tags: string[];
}

export interface Song {
  id: string;
  source: string;
  source_id: string | null;
  title: string;
  artist: string | null;
  album: string | null;
  duration: number | null;
  cover_url: string | null;
  style: string | null;
  theme: string | null;
  heat: number;
  tags: string[];
  audio_path: string | null;
  lrc_path: string | null;
  lrc_format: string | null;
  status: 'pending' | 'ready' | 'error';
  error: string | null;
  created_at: string | null;
}

export interface Wallpaper {
  id: string;
  source: string;
  source_id: string | null;
  url: string | null;
  cover_url: string | null;
  local_path: string | null;
  duration: number | null;
  width: number | null;
  height: number | null;
  theme: string | null;
  tags: string[];
  status: 'pending' | 'ready' | 'error';
  error: string | null;
  created_at: string | null;
}

export interface TemplateLayout {
  [ratio: string]: {
    resolution: [number, number];
    title: { x: number; y: number; fontsize: number; color: string };
    subtitle: {
      x: number;
      y: number;
      anchor?: string;
      fontsize: number;
      color: string;
      outline_color: string;
      outline_width: number;
    };
    progress_bar: { x: number; y: number; h: number; color: string };
  };
}

export interface Template {
  id: string;
  name: string;
  description: string | null;
  ratios: string[];
  layout: TemplateLayout;
  transitions: { type: string; duration: number } | null;
  is_default: boolean;
  created_at: string | null;
}

export interface Clip {
  id: string;
  song_id: string;
  wallpaper_id: string | null;
  template_id: string;
  ratio: '16:9' | '9:16';
  mode: 'full' | 'high_chorus';
  path: string | null;
  duration: number | null;
  width: number | null;
  height: number | null;
  thumbnail_path: string | null;
  status: 'pending' | 'rendering' | 'ready' | 'error';
  error: string | null;
  created_at: string | null;
  song?: { id: string; title: string; artist: string | null } | null;
}

export interface MixRule {
  filter: Record<string, unknown>;
  sort: 'heat_desc' | 'random' | 'title_asc' | 'custom';
  custom_order?: string[] | null;
  max_count?: number | null;
  max_total_duration?: number | null;
}

export interface MixItem {
  id: string;
  project_id: string;
  clip_id: string;
  order: number;
  transition: string | null;
  note: string | null;
}

export interface MixProject {
  id: string;
  name: string;
  ratio: '16:9' | '9:16';
  rule: MixRule;
  output_path: string | null;
  total_duration: number | null;
  clip_count: number | null;
  status: 'draft' | 'queued' | 'rendering' | 'ready' | 'error';
  error: string | null;
  created_at: string | null;
  items?: MixItem[];
}

export interface Job {
  id: string;
  type: string;
  status: 'pending' | 'running' | 'success' | 'failed' | 'interrupted' | 'canceled';
  progress: number;
  message: string | null;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface JobProgressEvent {
  job_id: string;
  status: string;
  progress: number | null;
  message: string | null;
}
