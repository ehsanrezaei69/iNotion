/** کارت تسک کانبان — شیشه‌ای با نوار اولویت */
import { useEffect, useRef } from "react";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import type { Task } from "../types";
import { Icon } from "./Icon";
import { dueClass, faDateShort, faNum, PRIORITY_FA, RECURRENCE_FA } from "../utils/fa";

export function parseSubtasks(raw?: string | null): { done: boolean; title: string }[] {
  if (!raw) return [];
  return raw.split("\u001e").flatMap((line) => {
    if (!line) return [];
    const cut = line.indexOf("\u001f");
    const status = cut < 0 ? line : line.slice(0, cut);
    const title = (cut < 0 ? "" : line.slice(cut + 1)).trim();
    if (!title) return [];
    return [{ done: status === "done", title }];
  });
}

export function TaskPersonMark({ task }: { task: Task }) {
  if (task.assigned_by) {
    const who = (task.assigned_by_name || "").trim() || "همکار";
    return (
      <span className="person-mark" title={`از طرف ${who}`}>
        <Icon name="user" size={13} />
      </span>
    );
  }
  if (!task.assignee_email) return null;
  const name = (task.assignee_name || "").trim();
  const done = task.mirror_status === "done";
  return (
    <span className="person-mark" title={name || "مسئول"}>
      {name ? <span className="avatar xs">{name.charAt(0)}</span> : <Icon name="user" size={13} />}
      {done && (
        <span className="person-done" aria-label="انجام شد">
          <Icon name="check" size={9} />
        </span>
      )}
    </span>
  );
}

export function KanbanCard({
  task, onOpen, dragDisabled = false,
}: { task: Task; onOpen: () => void; dragDisabled?: boolean }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: task.id,
    data: { status: task.status },
    /* بینندهٔ برد: جابه‌جایی غیرفعال */
    disabled: dragDisabled,
  });
  const skipClick = useRef(false);
  useEffect(() => {
    if (isDragging) skipClick.current = true;
  }, [isDragging]);

  const tags = task.tags ? task.tags.split(", ").filter(Boolean) : [];
  const colors = task.tag_colors ? task.tag_colors.split(", ") : [];
  const dc = dueClass(task.due_at);
  const subs = parseSubtasks(task.subtask_lines);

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
        <span className="kcard-name">{task.title}</span>
        {task.recurrence && (
          <span className="kcard-rec" title={`تکرار ${RECURRENCE_FA[task.recurrence]}`}>
            <Icon name="repeat" size={13} />
          </span>
        )}
        {((task.subtask_count || 0) > 0 || task.reminder_at) && (
          <span className="kcard-marks">
            {(task.subtask_count || 0) > 0 && (
              <span className="kcard-sub" title="زیرتسک دارد">
                <Icon name="list" size={14} />
              </span>
            )}
            {task.reminder_at && (
              <span className="kcard-bell" title="یادآور دارد">
                <Icon name="bell" size={14} />
              </span>
            )}
          </span>
        )}
      </div>
      {subs.length > 0 && (
        <ul className="kcard-subs">
          {subs.slice(0, 6).map((s, i) => (
            <li key={`${s.title}-${i}`} className={s.done ? "done" : ""}>
              <i className={s.done ? "on" : ""} aria-hidden="true" />
              <span>{s.title}</span>
            </li>
          ))}
          {subs.length > 6 && <li className="more">+{faNum(subs.length - 6)}</li>}
        </ul>
      )}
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
        <TaskPersonMark task={task} />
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
