/** نام نمایشی برد — با نام مالک برای بردهای مشترک */
export function boardDisplayName(b: {
  title: string;
  is_owner?: number | boolean;
  owner_name?: string | null;
  owner_email?: string | null;
}): string {
  const ownerLabel = (b.owner_name || b.owner_email || "").trim();
  const shared = b.is_owner === 0 || b.is_owner === false;
  if (ownerLabel) return shared ? `${b.title} · ${ownerLabel}` : b.title;
  return b.title;
}
