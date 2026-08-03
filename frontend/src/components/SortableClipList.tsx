// 可拖拽排序的片段列表（用于混排手动编排）
import { useState } from 'react';
import {
  DndContext,
  closestCenter,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from '@dnd-kit/core';
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { HolderOutlined } from '@ant-design/icons';
import { Tag } from 'antd';
import type { PreviewItem } from '@/api/mix';

interface SortableClipListProps {
  items: PreviewItem[];
  onChange: (items: PreviewItem[]) => void;
}

function fmtDur(s: number | null | undefined): string {
  if (!s) return '-';
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return `${m}:${String(sec).padStart(2, '0')}`;
}

function SortableRow({ item }: { item: PreviewItem }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: item.clip_id,
  });

  const style: React.CSSProperties = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.5 : 1,
    display: 'flex',
    alignItems: 'center',
    gap: 12,
    padding: '10px 12px',
    background: '#fff',
    border: '1px solid #f0f0f0',
    borderRadius: 6,
    marginBottom: 8,
    cursor: 'default',
  };

  return (
    <div ref={setNodeRef} style={style}>
      <span
        {...attributes}
        {...listeners}
        style={{ cursor: 'grab', color: '#bbb', fontSize: 18 }}
      >
        <HolderOutlined />
      </span>
      <span style={{ color: '#999', width: 24 }}>#{item.order}</span>
      <span style={{ flex: 1, fontWeight: 500 }}>{item.title}</span>
      <span style={{ color: '#888', fontSize: 13 }}>{item.artist ?? '-'}</span>
      <span style={{ color: '#aaa', fontSize: 13, width: 50, textAlign: 'right' }}>
        {fmtDur(item.duration)}
      </span>
      {item.transition !== 'none' && (
        <Tag color="blue">{item.transition}</Tag>
      )}
    </div>
  );
}

export default function SortableClipList({ items, onChange }: SortableClipListProps) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates })
  );

  function handleDragEnd(event: DragEndEvent) {
    const { active, over } = event;
    if (!over || active.id === over.id) return;
    const oldIndex = items.findIndex((i) => i.clip_id === active.id);
    const newIndex = items.findIndex((i) => i.clip_id === over.id);
    if (oldIndex < 0 || newIndex < 0) return;
    const next = arrayMove(items, oldIndex, newIndex).map((it, idx) => ({
      ...it,
      order: idx,
      // 第一段无转场
      transition: idx === 0 ? 'none' : it.transition,
    }));
    onChange(next);
  }

  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={handleDragEnd}>
      <SortableContext items={items.map((i) => i.clip_id)} strategy={verticalListSortingStrategy}>
        {items.map((item) => (
          <SortableRow key={item.clip_id} item={item} />
        ))}
      </SortableContext>
    </DndContext>
  );
}
