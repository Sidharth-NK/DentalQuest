/**
 * app/(app)/chapter/[slug]/page.tsx — Chapter Detail Page
 *
 * Shows chapter info and quiz actions:
 * - Start Quiz button (if not started or no sessions)
 * - Resume Quiz (if in progress)
 * - Retake Quiz + last score (if completed)
 *
 * [slug] in the folder name means this is a DYNAMIC route.
 * When you visit /chapter/ch01, Next.js passes { slug: "ch01" } as params.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter, useParams } from "next/navigation";
import { createClient } from "@/lib/supabase";
import { getChapter, startQuiz } from "@/lib/api";
import type { ChapterDetailResponse } from "@/lib/types";

export default function ChapterPage() {
  const supabase = createClient();
  const router = useRouter();
  const params = useParams();
  const slug = params.slug as string;

  const [data, setData] = useState<ChapterDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    async function load() {
      try {
        const { data: { session } } = await supabase.auth.getSession();
        if (!session) return;
        const result = await getChapter(slug, session.access_token);
        setData(result);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load chapter");
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [slug, supabase]);

  async function handleStartQuiz() {
    setStarting(true);
    setError("");
    try {
      const { data: { session } } = await supabase.auth.getSession();
      if (!session) return;
      const result = await startQuiz(slug, session.access_token);
      // Store questions in sessionStorage for the quiz page to read
      sessionStorage.setItem(`quiz_${result.session_id}`, JSON.stringify(result.questions));
      router.push(`/quiz/${result.session_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start quiz");
      setStarting(false);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-8 h-8 border-2 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!data) {
    return (
      <div className="bg-red-50 border border-red-200 text-red-700 px-6 py-4 rounded-lg">
        {error || "Chapter not found"}
      </div>
    );
  }

  const { chapter, latest_session } = data;
  const hasCompleted = latest_session?.completed_at !== null && latest_session?.completed_at !== undefined;
  const lastScore = latest_session?.score;

  return (
    <div className="max-w-2xl mx-auto animate-fade-in">
      {/* Back link */}
      <button
        onClick={() => router.push("/dashboard")}
        className="text-sm text-slate-500 hover:text-teal-600 mb-6 flex items-center gap-1 transition"
      >
        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 19l-7-7 7-7" />
        </svg>
        Back to Dashboard
      </button>

      {/* Chapter header card */}
      <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-8">
        <span className="text-6xl font-bold text-teal-600/15">
          {String(chapter.chapter_number).padStart(2, "0")}
        </span>
        <h1 className="text-2xl font-bold text-slate-900 mt-2 mb-3">
          {chapter.title}
        </h1>
        {chapter.description && (
          <p className="text-slate-500 leading-relaxed mb-6">
            {chapter.description}
          </p>
        )}

        {/* Error */}
        {error && (
          <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg mb-4 text-sm">
            {error}
          </div>
        )}

        {/* Last score (if completed before) */}
        {hasCompleted && lastScore !== undefined && (
          <div className="bg-teal-50 border border-teal-200 rounded-lg p-4 mb-6">
            <p className="text-sm text-teal-700">
              <strong>Last attempt:</strong>{" "}
              {Math.round(lastScore * 100)}% score
            </p>
          </div>
        )}

        {/* Quiz action buttons */}
        <div className="flex gap-3">
          <button
            onClick={handleStartQuiz}
            disabled={starting}
            className="bg-teal-600 hover:bg-teal-700 disabled:bg-teal-400 text-white font-medium px-6 py-2.5 rounded-lg transition"
          >
            {starting
              ? "Generating questions…"
              : hasCompleted
                ? "Retake Quiz"
                : latest_session && !hasCompleted
                  ? "Resume Quiz"
                  : "Start Quiz"}
          </button>
        </div>
      </div>
    </div>
  );
}
