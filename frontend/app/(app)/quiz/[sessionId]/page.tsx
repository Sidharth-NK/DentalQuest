/**
 * app/(app)/quiz/[sessionId]/page.tsx — Quiz Session Page
 *
 * This is the CORE interactive page. It manages:
 * 1. Loading the quiz session (questions from POST /quiz/start)
 * 2. Tracking which question the user is on
 * 3. Submitting answers one at a time to POST /quiz/answer
 * 4. Showing feedback (correct/incorrect + explanation)
 * 5. Auto-completing the quiz after the last question
 *
 * STATE MANAGEMENT:
 * The questions come from the quiz/start response and are stored
 * in sessionStorage so they survive page refreshes. The session_id
 * comes from the URL params.
 *
 * SECURITY:
 * The questions array from the server has NO correct_answer field.
 * We only learn the answer after submitting via POST /quiz/answer.
 */
"use client";

import { useEffect, useState, useCallback } from "react";
import { useRouter, useParams } from "next/navigation";
import { createClient } from "@/lib/supabase";
import { submitAnswer, completeQuiz } from "@/lib/api";
import QuizQuestion from "@/components/QuizQuestion";
import type { QuizQuestionData, QuizAnswerResponse } from "@/lib/types";

export default function QuizPage() {
  const supabase = createClient();
  const router = useRouter();
  const params = useParams();
  const sessionId = params.sessionId as string;

  // Quiz data
  const [questions, setQuestions] = useState<QuizQuestionData[]>([]);
  const [currentIndex, setCurrentIndex] = useState(0);

  // Current question state
  const [selectedOption, setSelectedOption] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [answerResult, setAnswerResult] = useState<QuizAnswerResponse | null>(null);

  // UI state
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [completing, setCompleting] = useState(false);
  const [error, setError] = useState("");

  // Load questions from sessionStorage
  useEffect(() => {
    const stored = sessionStorage.getItem(`quiz_${sessionId}`);
    if (stored) {
      const parsed = JSON.parse(stored) as QuizQuestionData[];
      setQuestions(parsed);
      setLoading(false);
    } else {
      setError("Quiz session not found. Please start a new quiz from the chapter page.");
      setLoading(false);
    }
  }, [sessionId]);

  // Get token helper
  const getToken = useCallback(async (): Promise<string | null> => {
    const { data: { session } } = await supabase.auth.getSession();
    return session?.access_token || null;
  }, [supabase]);

  // Submit the selected answer
  async function handleSubmitAnswer() {
    if (!selectedOption) return;
    setSubmitting(true);
    setError("");

    try {
      const token = await getToken();
      if (!token) return;

      const result = await submitAnswer(
        sessionId,
        currentIndex,
        selectedOption,
        token
      );
      setAnswerResult(result);
      setSubmitted(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to submit answer");
    } finally {
      setSubmitting(false);
    }
  }

  // Move to next question or complete quiz
  async function handleNext() {
    const isLast = currentIndex === questions.length - 1;

    if (isLast) {
      // Complete the quiz
      setCompleting(true);
      try {
        const token = await getToken();
        if (!token) return;
        const results = await completeQuiz(sessionId, token);
        // Store results for the results page
        sessionStorage.setItem(`results_${sessionId}`, JSON.stringify(results));
        // Clean up sessionStorage
        sessionStorage.removeItem(`quiz_${sessionId}`);
        router.push(`/results/${sessionId}`);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to complete quiz");
        setCompleting(false);
      }
    } else {
      // Go to next question — reset state
      setCurrentIndex(currentIndex + 1);
      setSelectedOption(null);
      setSubmitted(false);
      setAnswerResult(null);
    }
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center py-20">
        <div className="w-8 h-8 border-2 border-teal-600 border-t-transparent rounded-full animate-spin" />
      </div>
    );
  }

  if (questions.length === 0) {
    return (
      <div className="max-w-2xl mx-auto">
        <div className="bg-red-50 border border-red-200 text-red-700 px-6 py-4 rounded-lg">
          {error || "No questions found for this session."}
        </div>
      </div>
    );
  }

  const currentQuestion = questions[currentIndex];
  const isLast = currentIndex === questions.length - 1;
  const progress = ((currentIndex + 1) / questions.length) * 100;

  return (
    <div className="max-w-2xl mx-auto animate-fade-in">
      {/* Progress bar */}
      <div className="mb-8">
        <div className="flex items-center justify-between mb-2">
          <span className="text-sm font-medium text-slate-600">
            Question {currentIndex + 1} of {questions.length}
          </span>
          <span className="text-sm text-slate-400">
            {Math.round(progress)}%
          </span>
        </div>
        <div className="w-full h-2 bg-slate-200 rounded-full overflow-hidden">
          <div
            className="h-full bg-teal-500 rounded-full transition-all duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      {/* Question card */}
      <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-6 sm:p-8">
        <QuizQuestion
          question={currentQuestion.question}
          options={currentQuestion.options}
          selectedOption={selectedOption}
          submitted={submitted}
          correctAnswer={answerResult?.correct_option || null}
          explanation={answerResult?.explanation || null}
          onSelect={setSelectedOption}
        />

        {/* Error */}
        {error && (
          <div className="bg-red-50 border border-red-200 text-red-700 px-4 py-3 rounded-lg mt-4 text-sm">
            {error}
          </div>
        )}

        {/* Action buttons */}
        <div className="mt-6 flex justify-end gap-3">
          {!submitted ? (
            <button
              onClick={handleSubmitAnswer}
              disabled={!selectedOption || submitting}
              className="bg-teal-600 hover:bg-teal-700 disabled:bg-slate-300 disabled:cursor-not-allowed text-white font-medium px-6 py-2.5 rounded-lg transition"
            >
              {submitting ? "Checking…" : "Submit Answer"}
            </button>
          ) : (
            <button
              onClick={handleNext}
              disabled={completing}
              className="bg-teal-600 hover:bg-teal-700 disabled:bg-teal-400 text-white font-medium px-6 py-2.5 rounded-lg transition"
            >
              {completing
                ? "Finishing…"
                : isLast
                  ? "Finish Quiz"
                  : "Next Question →"}
            </button>
          )}
        </div>

        {/* Mastery indicator after answer */}
        {answerResult && (
          <div className="mt-4 pt-4 border-t border-slate-100 animate-slide-up">
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-500">
                {answerResult.concept_name}
              </span>
              <span className={`font-medium ${answerResult.is_correct ? "text-green-600" : "text-amber-600"}`}>
                Mastery: {Math.round(answerResult.p_know * 100)}%
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
