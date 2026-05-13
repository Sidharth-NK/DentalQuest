/**
 * app/(app)/profile/page.tsx — User Profile Page
 *
 * Shows:
 * - User display name and email
 * - Member since date
 * - Per-chapter progress with concept mastery bars
 *
 * Data comes from:
 * - Supabase Auth (user info)
 * - GET /user/progress (mastery data from our FastAPI backend)
 */
"use client";

import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase";
import { getUserProgress } from "@/lib/api";
import MasteryBar from "@/components/MasteryBar";
import type { UserProgressResponse } from "@/lib/types";

export default function ProfilePage() {
  const supabase = createClient();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [memberSince, setMemberSince] = useState("");
  const [progress, setProgress] = useState<UserProgressResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function load() {
      try {
        // User info from Supabase auth
        const { data: { user } } = await supabase.auth.getUser();
        if (user) {
          setDisplayName(user.user_metadata?.display_name || "Student");
          setEmail(user.email || "");
          setMemberSince(
            new Date(user.created_at).toLocaleDateString("en-GB", {
              day: "numeric",
              month: "long",
              year: "numeric",
            })
          );
        }

        // Progress data from FastAPI
        const { data: { session } } = await supabase.auth.getSession();
        if (session) {
          const data = await getUserProgress(session.access_token);
          setProgress(data);
        }
      } catch {
        // Silently handle
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [supabase]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-8 h-8 border-2 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto animate-fade-in">
      {/* User info card */}
      <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-6 mb-6">
        <div className="flex items-center gap-4">
          <div className="w-14 h-14 bg-teal-100 rounded-full flex items-center justify-center">
            <span className="text-xl font-bold text-teal-700">
              {displayName.charAt(0).toUpperCase()}
            </span>
          </div>
          <div>
            <h1 className="text-xl font-bold text-slate-900">{displayName}</h1>
            <p className="text-sm text-slate-500">{email}</p>
            <p className="text-xs text-slate-400 mt-1">
              Member since {memberSince}
            </p>
          </div>
        </div>
      </div>

      {/* Per-chapter progress */}
      {progress?.progress_by_chapter.map((chapter) => (
        <div
          key={chapter.chapter_slug}
          className="bg-white rounded-xl shadow-sm border border-slate-200 p-6 mb-4"
        >
          <h2 className="text-lg font-semibold text-slate-900 mb-1">
            {chapter.chapter_title}
          </h2>

          {/* Last attempt score */}
          {chapter.sessions.length > 0 && (
            <p className="text-sm text-slate-500 mb-4">
              Last attempt:{" "}
              <span className="font-medium text-slate-700">
                {Math.round(chapter.sessions[0].score * 100)}%
              </span>
              {chapter.sessions[0].completed_at && (
                <span className="text-slate-400 ml-2">
                  ({new Date(chapter.sessions[0].completed_at).toLocaleDateString()})
                </span>
              )}
            </p>
          )}

          {/* Concept mastery bars */}
          {chapter.concepts.length > 0 ? (
            <div className="space-y-2.5">
              {chapter.concepts.map((concept) => (
                <MasteryBar
                  key={concept.concept_name}
                  percentage={concept.p_know * 100}
                  label={concept.concept_name}
                />
              ))}
            </div>
          ) : (
            <p className="text-sm text-slate-400 italic">
              No quiz attempts yet
            </p>
          )}
        </div>
      ))}

      {/* Empty state */}
      {(!progress || progress.progress_by_chapter.length === 0) && (
        <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-8 text-center">
          <p className="text-slate-500">
            No progress yet. Start a quiz from the dashboard to begin tracking your mastery.
          </p>
        </div>
      )}
    </div>
  );
}
