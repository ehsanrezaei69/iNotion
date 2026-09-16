/** کارت تسک کانبان — شیشه‌ای با نوار اولویت */
import { useEffect, useRef } from "react";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import type { Task } from "../types";
import { Icon } from "./Icon";
import { dueClass, faDateShort, faNum, PRIORITY_FA, RECURRENCE_FA } from "../utils/fa";

export function KanbanCard({ task, onOpen }: { task: Task; onOpen: () => void }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
    data: { status: task.status },
  });
  const skipClick = useRef(false);
  useEffect(() => {
    if (isDragging) skipClick.current = true;
  }, [isDragging]);

  const tags = task.tags ? task.tags.split(", ").filter(Boolean) : [];
  const colors = task.tag_colors ? task.tag_colors.split(", ") : [];
  const dc = dueClass(task.due_at);

  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`kcard prio-${task.priority} ${isDragging ? "dragging" : ""}`}
      onClick={() => {
        if (skipClick.current) {
          skipClick.current = false;
          return;
        }
        onOpen();
      }}
      {...attributes}
      {...listeners}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === "Enter" && onOpen()}
    >
      <span className="kcard-accent" aria-hidden="true" />
      <div className="kcard-title">
        {task.title}
        {task.recurrence && (
          <span className="kcard-rec" title={`تکرار ${RECURRENCE_FA[task.recurrence]}`}>
            <Icon name="repeat" size={13} />
          </span>
        )}
      </div>
      <div className="kcard-meta">
        <span className={`prio-chip prio-chip-${task.priority}`}>
          <i />
          {PRIORITY_FA[task.priority]}
        </span>
        {task.due_at && (
          <span className={`due-chip ${dc}`}>
            <Icon name="calendar" size={12} />
            {faDateShort(task.due_at)}
          </span>
        )}
        {task.assignee_email && (
          <span className="avatar xs" title={task.assignee_email}>
            {task.assignee_email.trim().charAt(0).toUpperCase()}
          </span>
        )}
        {typeof task.position === "number" && false && <span>{faNum(task.position)}</span>}
      </div>
      {tags.length > 0 && (
        <div className="kcard-tags">
          {tags.map((n, i) => (
            <span
              key={n + i}
              className="tag-chip"
              style={{
                color: colors[i] || "#4f8ef7",
                borderColor: `${colors[i] || "#4f8ef7"}55`,
                background: `${colors[i] || "#4f8ef7"}14`,
              }}
            >
              {n}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
