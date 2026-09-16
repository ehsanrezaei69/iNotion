/** نشان رسمی ایوان پردیس — لوگوی مربعی بدون متن */
export function Logo({
  size = 36,
  className = "",
}: {
  size?: number;
  glow?: boolean;
  className?: string;
}) {
  return (
    <span
      className={`logo ${className}`}
      style={{ width: size, height: size }}
      aria-hidden="true"
    >
      <img
        src={`${import.meta.env.BASE_URL}ivan-pardis.png`}
        width={size}
        height={size}
        alt="ایوان پردیس"
        draggable={false}
      />
    </span>
  );
}
