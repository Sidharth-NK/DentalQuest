/**
 * components/MasteryBar.tsx — Coloured Progress Bar
 *
 * A reusable bar that shows mastery percentage.
 * Colour changes based on level:
 *   - Green (≥70%): Strong mastery
 *   - Amber (40–69%): Developing
 *   - Red (<40%): Needs work
 *
 * The bar animates on mount using CSS animation defined in globals.css.
 *
 * PROPS:
 * - percentage: 0–100
 * - label: Optional text shown next to the bar
 */

interface MasteryBarProps {
  percentage: number;
  label?: string;
}

export default function MasteryBar({ percentage, label }: MasteryBarProps) {
  // Clamp between 0 and 100
  const clamped = Math.min(100, Math.max(0, Math.round(percentage)));

  // Pick colour based on mastery level
  const barColor =
    clamped >= 70
      ? "bg-green-500"
      : clamped >= 40
        ? "bg-amber-500"
        : "bg-red-500";

  const textColor =
    clamped >= 70
      ? "text-green-700"
      : clamped >= 40
        ? "text-amber-700"
        : "text-red-700";

  return (
    <div className="flex items-center gap-3">
      {label && (
        <span className="text-sm text-slate-600 min-w-0 truncate flex-1">
          {label}
        </span>
      )}
      <div className="flex items-center gap-2 flex-shrink-0">
        <div className="w-24 h-2 bg-slate-100 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full mastery-bar-fill ${barColor}`}
            style={{ width: `${clamped}%` }}
          />
        </div>
        <span className={`text-xs font-medium ${textColor} w-8 text-right`}>
          {clamped}%
        </span>
      </div>
    </div>
  );
}
