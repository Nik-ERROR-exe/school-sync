import React, { useEffect, useState } from 'react';
import { Check, Loader2, RotateCw } from 'lucide-react';
import { CellSaveStatus } from '../utils/useResultCellSaver';

interface ResultComponentCellProps {
  value: string;
  maxMarks: number;
  status?: CellSaveStatus;
  errorMessage?: string;
  onCellFocus?: () => void;
  onCellBlur?: () => void;
  onCommit: (value: string) => void;
  onValidationError: (typedValue: string, message: string) => void;
  onRetry: () => void;
}

export const ResultComponentCell: React.FC<ResultComponentCellProps> = ({
  value,
  maxMarks,
  status = 'idle',
  errorMessage,
  onCellFocus,
  onCellBlur,
  onCommit,
  onValidationError,
  onRetry,
}) => {
  const [local, setLocal] = useState<string>(value);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) {
      setLocal(value);
    }
  }, [value, focused]);

  const handleFocus = () => {
    setFocused(true);
    onCellFocus?.();
  };

  const handleBlur = () => {
    setFocused(false);
    onCellBlur?.();
    const trimmed = local.trim();
    if (trimmed === '') {
      if (value !== '' || status === 'error') {
        onCommit('');
      }
      return;
    }
    const upper = trimmed.toUpperCase();
    if (upper === 'AB' || upper === 'EX') {
      setLocal(upper);
      if (upper !== value || status === 'error') {
        onCommit(upper);
      }
      return;
    }
    if (!/^\d+(\.\d+)?$/.test(trimmed)) {
      onValidationError(trimmed, `Enter 0–${maxMarks}, AB (Absent), or EX (Exempt).`);
      return;
    }
    const num = parseFloat(trimmed);
    if (Number.isNaN(num) || num < 0 || num > maxMarks) {
      onValidationError(trimmed, `Marks must be between 0 and ${maxMarks}, AB, or EX.`);
      return;
    }
    if (trimmed !== value || status === 'error') {
      onCommit(trimmed);
    }
  };

  const upperVal = local.trim().toUpperCase();
  const specialValueClass =
    upperVal === 'AB'
      ? 'text-rose-700 dark:text-rose-300 font-bold'
      : upperVal === 'EX'
      ? 'text-slate-600 dark:text-slate-300 font-bold'
      : 'text-[#0F172A] dark:text-[#F8FAFC]';

  const borderClass =
    status === 'error'
      ? 'border-red-500 dark:border-red-500 ring-1 ring-red-500/30 bg-red-50/40 dark:bg-red-950/20'
      : status === 'saving'
      ? 'border-amber-400 dark:border-amber-500 bg-amber-50/30 dark:bg-amber-950/20'
      : status === 'saved'
      ? 'border-emerald-500 dark:border-emerald-400 bg-emerald-50/30 dark:bg-emerald-950/20'
      : focused
      ? 'border-[#1769FF] dark:border-[#3B82F6] ring-2 ring-[#1769FF]/20 dark:ring-[#3B82F6]/25 bg-white dark:bg-[#161D29]'
      : 'border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#121A27] hover:border-blue-400/60 dark:hover:border-blue-500/60';

  return (
    <div className="inline-flex flex-col items-center gap-0.5">
      <div className="relative inline-flex items-center">
        <input
          type="text"
          inputMode="decimal"
          value={local}
          onChange={(e) => setLocal(e.target.value)}
          onFocus={handleFocus}
          onBlur={handleBlur}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              (e.target as HTMLInputElement).blur();
            }
          }}
          title={
            status === 'error'
              ? errorMessage
              : `Enter 0–${maxMarks}, AB (Absent), or EX (Exempt)`
          }
          aria-label="Enter mark (or AB / EX)"
          aria-invalid={status === 'error'}
          className={`
            w-14 md:w-16 px-1.5 py-1 text-xs font-semibold text-center rounded-lg border
            transition-all duration-150 outline-hidden font-body
            ${borderClass} ${specialValueClass}
          `}
        />
        {status === 'saving' && (
          <Loader2
            className="h-2.5 w-2.5 animate-spin text-amber-600 dark:text-amber-400 absolute -top-1 -right-1 bg-white dark:bg-[#10151F] rounded-full"
            aria-label="Saving"
          />
        )}
        {status === 'saved' && (
          <Check
            className="h-2.5 w-2.5 text-emerald-600 dark:text-emerald-400 absolute -top-1 -right-1 bg-white dark:bg-[#10151F] rounded-full"
            aria-label="Saved"
          />
        )}
      </div>
      {status === 'error' && (
        <button
          type="button"
          onClick={onRetry}
          title={errorMessage || 'Save failed — click to retry'}
          className="inline-flex items-center gap-0.5 text-[10px] font-bold text-red-600 dark:text-red-400 hover:underline cursor-pointer"
        >
          <RotateCw className="h-2.5 w-2.5" />
          Retry
        </button>
      )}
    </div>
  );
};
