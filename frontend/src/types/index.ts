// 后端 API 对应的类型定义

// 搜索结果命中的本地曲库记录（避免重复下载）
export interface SongLocalMatch {
  id: string;
  title: string;
  artist: string | null;
  source: string;
  status: 'pending' | 'ready' | 'error' | 'imported';
  has_audio: boolean;
  match: 'exact' | 'title' | 'fuzzy';
}

// 可播放性预检结果（网易云搜索预览阶段批量判定）
export interface SongPlayability {
  status: 'ok' | 'vip' | 'trial' | 'unavailable';
  message?: string;
}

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
  local_match?: SongLocalMatch | null;
  playability?: SongPlayability | null;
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
  status: 'pending' | 'ready' | 'error' | 'imported';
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
  status: 'pending' | 'ready' | 'error' | 'imported';
  error: string | null;
  created_at: string | null;
}

// 素材搜索/下载通用元数据（对应后端 MaterialMeta）
export interface MaterialMeta {
  source: string;
  source_id: string;
  media_type: 'image' | 'video';
  url: string;
  cover_url: string;
  width: number;
  height: number;
  duration: number | null;
  tags: string[];
  theme: string | null;
}

// 模板字体配置（如日语模板指定 Noto Serif JP）
export interface TemplateFont {
  family: string;
  file?: string;
}

export interface TemplateRatioLayout {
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
}

export interface TemplateLayout {
  // 顶层可选 font 键（锁定字体）；其余键为宽高比（"16:9"/"9:16"）
  font?: TemplateFont;
  [ratio: string]: TemplateRatioLayout | TemplateFont | undefined;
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
  transition?: 'none' | 'fade' | 'xfade';
  transition_duration?: number;
  ratio?: string | null;
  // 封面片头：合成时先生成封面，作为最终视频前 N 秒片头
  intro_cover?: boolean;
  intro_duration?: number;
  intro_fade_out?: number;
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
  output_local_path?: string | null;
  total_duration: number | null;
  clip_count: number | null;
  status: 'draft' | 'queued' | 'rendering' | 'ready' | 'error';
  error: string | null;
  // 发布信息（一键生成，可手动编辑）
  publish_title?: string | null;
  publish_description?: string | null;
  publish_tags?: string[];
  cover_landscape_path?: string | null;  // 横屏封面（B站）
  cover_landscape_local_path?: string | null;
  cover_portrait_path?: string | null;   // 竖屏封面（抖音）
  cover_portrait_local_path?: string | null;
  cover_ratio_4_3_path?: string | null;  // 4:3封面（B站首页）
  cover_ratio_4_3_local_path?: string | null;
  cover_label_mode?: 'title_artist' | 'title' | null;  // 封面每格文字模式，默认歌名+歌手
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
  result?: Record<string, unknown> | null;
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
  type?: string;
  status: string;
  progress: number | null;
  message: string | null;
  result?: Record<string, unknown> | null;
}

// ── Agent 编排（会话式）──

export interface AgentSession {
  id: string;
  title: string;
  goal: string;
  ratio: string;
  mode: string;
  status: 'idle' | 'running' | 'waiting_card' | 'done' | 'error' | 'cancelled';
  error: string | null;
  result_json: string | null;
  is_active?: boolean;
  is_waiting_card?: boolean;
  current_card_id?: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface AgentMessage {
  id: string;
  session_id: string;
  seq: number;
  role: 'user' | 'assistant' | 'tool' | 'system';
  content: string | null;
  tool_calls_json: string | null;
  tool_call_id: string | null;
  tool_status: string | null;
  card_id: string | null;
  card_type: string | null;
  card_data_json: string | null;
  card_response_json: string | null;
  created_at: string | null;
}

// ── Agent SSE 事件类型 ──

export type AgentEventType =
  | 'thinking'
  | 'thinking_start'
  | 'thinking_done'
  | 'tool_start'
  | 'tool_end'
  | 'card'
  | 'message'
  | 'done'
  | 'error'
  | 'cancelled'
  | 'status';

export interface AgentEvent {
  type: AgentEventType;
  // thinking
  text?: string;
  // tool_start / tool_end
  tool?: string;
  summary?: string;
  success?: boolean;
  result?: Record<string, unknown>;
  // card
  card_id?: string;
  card_type?: 'song_selection' | 'program_confirm' | 'metadata_review' | 'simple_confirm';
  data?: Record<string, unknown>;
  // error
  error?: string;
  recoverable?: boolean;
  // done
  program?: VideoProgram;
  // status
  status?: string;
}

// ── 卡片数据接口 ──

export interface SongCandidate {
  source_id: string;
  source?: string;
  title: string;
  artist: string;
  heat: number;
  duration: number;
}

export interface SongSelectionCardData {
  title: string;
  songs: SongCandidate[];
  min_select: number;
  max_select: number;
}

export interface ProgramSong {
  title: string;
  artist: string;
  status: 'cached' | 'need_download' | 'downloading' | 'rendering' | 'ready' | 'error';
  duration: number;
  clip_id?: string;
  song_id?: string;
}

export interface ProgramConfirmCardData {
  title: string;
  program_name: string;
  ratio: string;
  mode: string;
  songs: ProgramSong[];
  total_duration: number;
}

export interface MetadataReviewCardData {
  title: string;
  description: string;
  tags: string[];
  cover_prompt: string;
}

export interface SimpleConfirmCardData {
  question: string;
  detail?: string;
}

// ── 成果卡片（LLM 输出的 <!--RESULT--> 结构化数据）──
// 注意：与 VideoProgram 不同，这是 LLM 直接产出的原始结构，
// program 项里是 no/title/artist/clip_id，无 song_id/status/duration。
export interface ResultProgramEntry {
  no?: number;
  title: string;
  artist?: string;
  clip_id?: string | null;
}

export interface ResultCardData {
  title: string;
  description?: string;
  tags?: string[];
  cover_prompt?: string;
  program?: ResultProgramEntry[];
  mix_project_id?: string | null;
  output_path?: string | null;
}

export interface VideoProgramEntry {
  order: number;
  song_id: string;
  title: string;
  artist: string;
  clip_id: string | null;
  status: string;
  duration?: number;
  note?: string;
}

export interface VideoProgram {
  id: string;
  agent_session_id: string | null;
  title: string;
  description: string | null;
  tags: string[];
  cover_prompt: string | null;
  program: VideoProgramEntry[];
  ratio: string;
  mix_project_id: string | null;
  output_path: string | null;
  total_duration: number | null;
  status: 'draft' | 'executing' | 'ready' | 'error';
  error: string | null;
  created_at: string | null;
  updated_at: string | null;
}
