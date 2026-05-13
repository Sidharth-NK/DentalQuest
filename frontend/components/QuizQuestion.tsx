/**
 * components/QuizQuestion.tsx — Single Quiz Question Display
 *
 * Handles the visual state of a single question:
 * - Before submission: Options are selectable cards
 * - After submission: Correct option turns green, wrong turns red
 * - Explanation text appears after submission
 *
 * This component does NOT manage which question is displayed —
 * that's the parent quiz page's job. This only renders one question.
 *
 * PROPS:
 * - question: The question text
 * - options: { A, B, C, D } object
 * - selectedOption: Which option the user clicked (or null)
 * - submitted: Whether the answer has been submitted
 * - correctAnswer: Only available AFTER submission (from server)
 * - explanation: Shown after submission
 * - onSelect: Callback when user clicks an option
 */

interface QuizQuestionProps {
  question: string;
  options: { A: string; B: string; C: string; D: string };
  selectedOption: string | null;
  submitted: boolean;
  correctAnswer: string | null;
  explanation: string | null;
  onSelect: (option: string) => void;
}

const OPTION_LABELS = ["A", "B", "C", "D"] as const;

export default function QuizQuestion({
  question,
  options,
  selectedOption,
  submitted,
  correctAnswer,
  explanation,
  onSelect,
}: QuizQuestionProps) {
  function getOptionStyle(label: string): string {
    const base =
      "w-full text-left p-4 rounded-lg border-2 transition-all duration-200 flex items-start gap-3";

    if (submitted && correctAnswer) {
      // After submission: show correct/incorrect
      if (label === correctAnswer) {
        return `${base} border-green-500 bg-green-50 text-green-900`;
      }
      if (label === selectedOption && label !== correctAnswer) {
        return `${base} border-red-500 bg-red-50 text-red-900`;
      }
      return `${base} border-slate-200 bg-slate-50 text-slate-400`;
    }

    // Before submission: show selection state
    if (label === selectedOption) {
      return `${base} border-teal-500 bg-teal-50 text-slate-900`;
    }
    return `${base} border-slate-200 bg-white text-slate-700 hover:border-teal-300 hover:bg-teal-50/50 cursor-pointer`;
  }

  return (
    <div className="animate-fade-in">
      {/* Question text */}
      <h2 className="text-xl font-semibold text-slate-900 mb-6 leading-relaxed">
        {question}
      </h2>

      {/* Option cards */}
      <div className="space-y-3">
        {OPTION_LABELS.map((label) => (
          <button
            key={label}
            onClick={() => !submitted && onSelect(label)}
            disabled={submitted}
            className={getOptionStyle(label)}
          >
            {/* Letter badge */}
            <span
              className={`w-7 h-7 rounded-full flex items-center justify-center text-sm font-bold flex-shrink-0 ${
                submitted && correctAnswer === label
                  ? "bg-green-500 text-white"
                  : submitted && selectedOption === label && label !== correctAnswer
                    ? "bg-red-500 text-white"
                    : selectedOption === label
                      ? "bg-teal-600 text-white"
                      : "bg-slate-200 text-slate-600"
              }`}
            >
              {label}
            </span>
            {/* Option text */}
            <span className="flex-1 text-sm leading-relaxed pt-0.5">
              {options[label as keyof typeof options]}
            </span>
          </button>
        ))}
      </div>

      {/* Explanation (shown after submission) */}
      {submitted && explanation && (
        <div className="mt-6 p-4 bg-blue-50 border border-blue-200 rounded-lg animate-slide-up">
          <p className="text-sm font-medium text-blue-800 mb-1">Explanation</p>
          <p className="text-sm text-blue-700 leading-relaxed">
            {explanation}
          </p>
        </div>
      )}
    </div>
  );
}
