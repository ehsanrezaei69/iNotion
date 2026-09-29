/** چیدمان کانبان: مقصد رها کردن و ترتیب نهایی ستون‌ها */

export interface DropRect {
  id: string | number;
  top: number;
  left: number;
  right: number;
  bottom: number;
  height: number;
}

const CARD_GAP_SLACK = 14;

function isColumnId(id: string | number): boolean {
  return String(id).startsWith("col-");
}

function containsPoint(rect: DropRect, x: number, y: number): boolean {
  return x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
}

/**
 * کارت زیر اشاره‌گر بر ستون اولویت دارد.
 * اگر اشاره‌گر در فاصلهٔ بین کارت‌های همان ستون باشد، نزدیک‌ترین کارت انتخاب می‌شود.
 * فضای خالی زیر ستون (بیرون پشتهٔ کارت‌ها) خود ستون است تا تسک به ابتدای آن برود.
 */
export function pickKanbanDropId(
  pointer: { x: number; y: number },
  activeId: string | number,
  rects: DropRect[],
): string | number | null {
  const others = rects.filter((rect) => String(rect.id) !== String(activeId));
  const card = others.find((rect) => !isColumnId(rect.id) && containsPoint(rect, pointer.x, pointer.y));
  if (card) return card.id;

  const column = others.find((rect) => isColumnId(rect.id) && containsPoint(rect, pointer.x, pointer.y));
  if (!column) return null;

  let closestId: string | number | null = null;
  let closest = Infinity;
  for (const rect of others) {
    if (isColumnId(rect.id)) continue;
    const sameColumn = rect.left < column.right && rect.right > column.left;
    if (!sameColumn) continue;
    if (pointer.y < rect.top - CARD_GAP_SLACK || pointer.y > rect.bottom + CARD_GAP_SLACK) continue;
    const mid = rect.top + rect.height / 2;
    const dist = Math.abs(pointer.y - mid);
    if (dist < closest) {
      closest = dist;
      closestId = rect.id;
    }
  }
  return closestId ?? column.id;
}

export function reorderKanbanColumns<T extends { id: number; status: S }, S extends string>(
  cols: Record<S, T[]>,
  taskId: number,
  fromStatus: S,
  targetStatus: S,
  overTaskId: number | null,
): Record<S, T[]> | null {
  const next = {} as Record<S, T[]>;
  (Object.keys(cols) as S[]).forEach((key) => {
    next[key] = cols[key].slice();
  });

  const fromList = next[fromStatus];
  const fromIdx = fromList.findIndex((task) => task.id === taskId);
  if (fromIdx < 0) return null;
  if (overTaskId === taskId) return null;

  if (fromStatus === targetStatus) {
    let toIdx = 0;
    if (overTaskId != null) {
      toIdx = fromList.findIndex((task) => task.id === overTaskId);
      if (toIdx < 0) return null;
    }
    if (toIdx === fromIdx) return null;
    const [moved] = fromList.splice(fromIdx, 1);
    fromList.splice(toIdx, 0, moved);
    return next;
  }

  const [moved] = fromList.splice(fromIdx, 1);
  const targetList = next[targetStatus];
  let insertAt = 0;
  if (overTaskId != null) {
    const overIdx = targetList.findIndex((task) => task.id === overTaskId);
    if (overIdx < 0) return null;
    insertAt = overIdx;
  }
  targetList.splice(insertAt, 0, { ...moved, status: targetStatus });
  return next;
}
