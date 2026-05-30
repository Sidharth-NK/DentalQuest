/**
 * app/(app)/dashboard/page.tsx — Dashboard Page (SERVER COMPONENT)
 *
 * This is now a Server Component. It fetches data directly on the server
 * during the request. This is faster because:
 * 1. No "loading" state needed on the client.
 * 2. The data is ready as soon as the HTML reaches the browser.
 * 3. Securely accesses the Supabase session via cookies.
 */
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase-server";
import { getChapters } from "@/lib/api";
import ChapterCard from "@/components/ChapterCard";
import UploadMaterialButton from "@/components/UploadMaterialButton";

export default async function DashboardPage() {
  const supabase = createClient();

  // 1. Get the current user session on the server
  const { data: { session } } = await supabase.auth.getSession();

  // 2. If no session, redirect to login (Server-side guard)
  if (!session) {
    redirect("/login");
  }

  // 3. Fetch data from FastAPI using the session token
  // Since this is a server component, we just await the data
  const data = await getChapters(session.access_token);
  const user = session.user;
  const displayName = user.user_metadata?.display_name || "Student";
  const masteryPercent = Math.round(data.overall_mastery * 100);

  return (
    <div className="animate-fade-in">
      {/* Welcome header */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between mb-8 gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Welcome back, {displayName}
          </h1>
          <p className="text-slate-500 mt-1">
            Continue your dental radiology studies
          </p>
        </div>

        <div className="flex items-center gap-4 flex-wrap md:justify-end">
          {/* Upload Material Button */}
          <UploadMaterialButton token={session.access_token} />

          {/* Overall mastery indicator */}
          <div className="flex items-center gap-3 bg-white rounded-xl shadow-sm border border-slate-200 px-5 py-3">
            <div className="relative w-12 h-12">
              <svg className="w-12 h-12 -rotate-90" viewBox="0 0 36 36">
                <path
                  d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                  fill="none"
                  stroke="#e2e8f0"
                  strokeWidth="3"
                />
                <path
                  d="M18 2.0845 a 15.9155 15.9155 0 0 1 0 31.831 a 15.9155 15.9155 0 0 1 0 -31.831"
                  fill="none"
                  stroke="#0d9488"
                  strokeWidth="3"
                  strokeDasharray={`${masteryPercent}, 100`}
                  className="transition-all duration-1000"
                />
              </svg>
              <span className="absolute inset-0 flex items-center justify-center text-xs font-bold text-teal-700">
                {masteryPercent}%
              </span>
            </div>
            <div>
              <p className="text-xs text-slate-500">Overall Mastery</p>
              <p className="text-sm font-semibold text-slate-900">
                {masteryPercent >= 70
                  ? "Strong"
                  : masteryPercent >= 40
                    ? "Developing"
                    : "Getting Started"}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* Chapter grid */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        {data.chapters.map((ch) => (
          <ChapterCard
            key={ch.id}
            chapterNumber={ch.chapter_number}
            title={ch.title}
            slug={ch.slug}
            status={ch.status}
            mastery={ch.mastery}
          />
        ))}
      </div>
    </div>
  );
}

