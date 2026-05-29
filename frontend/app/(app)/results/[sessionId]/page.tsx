/**
 * app/(app)/results/[sessionId]/page.tsx — Quiz Results Page
 *
 * Shown after completing a quiz. Displays:
 * - Large score display (e.g., 8/10 or 80%)
 * - Per-concept mastery table with coloured bars
 * - Strongest and weakest concepts highlighted
 * - Retake Quiz and Next Chapter buttons
 *
 * The data comes from the quiz/complete response stored in the
 * quiz page, or can be re-fetched from the session.
 */
"use client";

import { useEffect, useState } from "react";
import { useRouter, useParams } from "next/navigation";
import { createClient } from "@/lib/supabase";
import { getChapters } from "@/lib/api";
import MasteryBar from "@/components/MasteryBar";
import type { QuizCompleteResponse, Chapter } from "@/lib/types";

export default function ResultsPage() {
  const supabase = createClient();
  const router = useRouter();
  const params = useParams();
  const sessionId = params.sessionId as string;

  const [results, setResults] = useState<QuizCompleteResponse | null>(null);
  const [chapters, setChapters] = useState<Chapter[]>([]);
  const [currentChapterSlug, setCurrentChapterSlug] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        // Load results from sessionStorage
        const stored = sessionStorage.getItem(`results_${sessionId}`);
        if (stored) {
          setResults(JSON.parse(stored));
        }

        // Load chapters to find current and next
        const { data: { session } } = await supabase.auth.getSession();
        if (session) {
          const chapData = await getChapters(session.access_token);
          setChapters(chapData.chapters);

          // Find which chapter this quiz belongs to
          const chapterSlugStored = sessionStorage.getItem(`quiz_chapter_${sessionId}`);
          if (chapterSlugStored) {
            setCurrentChapterSlug(chapterSlugStored);
          }
        }
      } catch {
        // Silently handle — results may not be available
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [sessionId, supabase]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-8 h-8 border-2 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (!results) {
    return (
      <div className="max-w-2xl mx-auto text-center py-20">
        <h2 className="text-xl font-semibold text-slate-900 mb-2">Quiz Complete</h2>
        <p className="text-slate-500 mb-6">Your results have been saved.</p>
        <button
          onClick={() => router.push("/dashboard")}
          className="bg-teal-600 hover:bg-teal-700 text-white font-medium px-6 py-2.5 rounded-lg transition"
        >
          Back to Dashboard
        </button>
      </div>
    );
  }

  const scorePercent = Math.round(results.final_score * 100);
  const mastery = results.per_concept_mastery || [];

  // Find strongest and weakest concepts
  const sorted = [...mastery].sort((a, b) => b.p_know - a.p_know);
  const strongest = sorted[0];
  const weakest = sorted[sorted.length - 1];

  // Find next chapter
  const currentIdx = chapters.findIndex((c) => c.slug === currentChapterSlug);
  const nextChapter = currentIdx >= 0 && currentIdx < chapters.length - 1
    ? chapters[currentIdx + 1]
    : null;

  return (
    <div className="max-w-2xl mx-auto animate-fade-in">
      {/* Score card */}
      <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-8 text-center mb-6">
        <p className="text-sm text-slate-500 mb-2">Your Score</p>
        <div className="text-6xl font-bold text-slate-900 mb-1">
          {results.correct_answers}/{results.total_questions}
        </div>
        <div className={`text-2xl font-semibold ${
          scorePercent >= 70 ? "text-green-600" :
          scorePercent >= 40 ? "text-amber-600" : "text-red-600"
        }`}>
          {scorePercent}%
        </div>
        <p className="text-slate-500 mt-2">
          {scorePercent >= 80
            ? "Excellent work!"
            : scorePercent >= 60
              ? "Good progress — keep studying!"
              : "Review the concepts and try again."}
        </p>
      </div>

      {/* Strongest / Weakest */}
      {mastery.length > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-6">
          {strongest && (
            <div className="bg-green-50 border border-green-200 rounded-lg p-4">
              <p className="text-xs text-green-600 font-medium mb-1">Strongest Concept</p>
              <p className="text-sm font-semibold text-green-900 truncate">
                {strongest.concept_name}
              </p>
              <p className="text-xs text-green-700 mt-1">
                {Math.round(strongest.p_know * 100)}% mastery
              </p>
            </div>
          )}
          {weakest && weakest !== strongest && (
            <div className="bg-red-50 border border-red-200 rounded-lg p-4">
              <p className="text-xs text-red-600 font-medium mb-1">Needs Work</p>
              <p className="text-sm font-semibold text-red-900 truncate">
                {weakest.concept_name}
              </p>
              <p className="text-xs text-red-700 mt-1">
                {Math.round(weakest.p_know * 100)}% mastery
              </p>
            </div>
          )}
        </div>
      )}

      {/* Concept mastery table */}
      {mastery.length > 0 && (
        <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-6 mb-6">
          <h3 className="text-sm font-semibold text-slate-900 mb-4">
            Concept Mastery
          </h3>
          <div className="space-y-3">
            {mastery.map((concept) => (
              <MasteryBar
                key={concept.concept_name}
                percentage={concept.p_know * 100}
                label={concept.concept_name}
              />
            ))}
          </div>
        </div>
      )}

      {/* Action buttons */}
      <div className="flex gap-3">
        <button
          onClick={() => {
            if (currentChapterSlug) {
              router.push(`/chapter/${currentChapterSlug}`);
            } else {
              router.push("/dashboard");
            }
          }}
          className="bg-teal-600 hover:bg-teal-700 text-white font-medium px-6 py-2.5 rounded-lg transition"
        >
          Retake Quiz
        </button>
        {nextChapter ? (
          <button
            onClick={() => router.push(`/chapter/${nextChapter.slug}`)}
            className="bg-slate-600 hover:bg-slate-700 text-white font-medium px-6 py-2.5 rounded-lg transition"
          >
            Next Chapter →
          </button>
        ) : (
          <button
            onClick={() => router.push("/dashboard")}
            className="bg-slate-200 hover:bg-slate-300 text-slate-700 font-medium px-6 py-2.5 rounded-lg transition"
          >
            Back to Dashboard
          </button>
        )}
      </div>
    </div>
  );
}
