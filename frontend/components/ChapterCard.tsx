/**
 * components/ChapterCard.tsx — Chapter Preview Card
 *
 * Displayed on the Dashboard in a grid. Each card shows:
 * - Chapter number (large styled numeral)
 * - Title
 * - Status badge (colour-coded)
 * - Mastery bar
 *
 * The entire card is clickable and navigates to /chapter/{slug}.
 *
 * DESIGN NOTES:
 * - White background with subtle shadow (academic feel)
 * - Teal left border accent
 * - Slight lift on hover (transform: translateY)
 */
import Link from "next/link";
import type { ChapterStatus } from "@/lib/types";
import MasteryBar from "./MasteryBar";

interface ChapterCardProps {
  chapterNumber: number;
  title: string;
  slug: string;
  status: ChapterStatus;
  mastery: number;
}

const STATUS_CONFIG: Record<
  ChapterStatus,
  { label: string; bg: string; text: string }
> = {
  not_started: { label: "Not Started", bg: "bg-slate-100", text: "text-slate-600" },
  in_progress: { label: "In Progress", bg: "bg-amber-100", text: "text-amber-700" },
  completed:   { label: "Completed",   bg: "bg-green-100", text: "text-green-700" },
};

export default function ChapterCard({
  chapterNumber,
  title,
  slug,
  status,
  mastery,
}: ChapterCardProps) {
  const statusInfo = STATUS_CONFIG[status];

  return (
    <Link href={`/chapter/${slug}`}>
      <div className="bg-white rounded-xl shadow-sm border border-slate-200 border-l-4 border-l-teal-500 p-6 hover:shadow-md hover:-translate-y-0.5 transition-all duration-200 cursor-pointer h-full flex flex-col">
        {/* Top row: chapter number + status badge */}
        <div className="flex items-start justify-between mb-4">
          <span className="text-4xl font-bold text-teal-600/20">
            {String(chapterNumber).padStart(2, "0")}
          </span>
          <span
            className={`text-xs font-medium px-2.5 py-1 rounded-full ${statusInfo.bg} ${statusInfo.text}`}
          >
            {statusInfo.label}
          </span>
        </div>

        {/* Title */}
        <h3 className="text-lg font-semibold text-slate-900 mb-3 leading-snug flex-1">
          {title}
        </h3>

        {/* Mastery bar */}
        <MasteryBar percentage={mastery * 100} label="Mastery" />
      </div>
    </Link>
  );
}
