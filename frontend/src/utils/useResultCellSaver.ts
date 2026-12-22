import { useCallback, useEffect, useRef, useState } from 'react';
import { toast } from 'react-hot-toast';
import { ResultCellGroupDTO, ResultCellPatchPayload, ResultCellSubjectDTO } from '../api/results';
import { getApiErrorMessage } from './apiError';

export type CellSaveStatus = 'idle' | 'saving' | 'saved' | 'error';

export interface OverallStudentSummary {
  student_id: number;
  total_obtained: number | null;
  total_max: number;
  percentage: number | null;
  grade: string | null;
  result_status: 'PASS' | 'FAIL' | 'INCOMPLETE' | null;
  rank: number | null;
}

export interface GridSubjectRowLike {
  subject_id: number;
  subject_name: string;
  kind?: 'SCORED' | 'GRADE_ONLY';
  group_id?: number | null;
  components: { component_code: string; marks_obtained: number | null; mark_status?: string }[];
  marks_obtained: number | null;
  total_marks: number | null;
  percentage: number | null;
  grade: string | null;
  status: string | null;
  result_id: number | null;
}

export function formatServerCellValue(comp: {
  marks_obtained: number | null;
  mark_status?: string;
}): string {
  const st = (comp.mark_status || 'ENTERED').toUpperCase();
  if (st === 'ABSENT') return 'AB';
  if (st === 'EXEMPT') return 'EX';
  if (comp.marks_obtained !== null && comp.marks_obtained !== undefined) {
    return String(comp.marks_obtained);
  }
  return '';
}

interface ParsedCellToken {
  valid: boolean;
  marks_obtained: number | null;
  mark_status: 'ENTERED' | 'ABSENT' | 'EXEMPT';
  display: string;
}

export function parseCellInputToken(raw: string): ParsedCellToken {
  const trimmed = raw.trim();
  if (trimmed === '') {
    return { valid: true, marks_obtained: null, mark_status: 'ENTERED', display: '' };
  }
  const upper = trimmed.toUpperCase();
  if (upper === 'AB') {
    return { valid: true, marks_obtained: null, mark_status: 'ABSENT', display: 'AB' };
  }
  if (upper === 'EX') {
    return { valid: true, marks_obtained: null, mark_status: 'EXEMPT', display: 'EX' };
  }
  if (/^\d+(\.\d+)?$/.test(trimmed)) {
    const parsed = parseFloat(trimmed);
    if (Number.isFinite(parsed) && parsed >= 0) {
      return { valid: true, marks_obtained: parsed, mark_status: 'ENTERED', display: trimmed };
    }
  }
  return { valid: false, marks_obtained: null, mark_status: 'ENTERED', display: trimmed };
}

export interface GridStudentLike extends OverallStudentSummary {
  subjects: GridSubjectRowLike[];
  group_results?: Record<string, ResultCellGroupDTO>;
}

interface UseResultCellSaverOptions<TStudent extends GridStudentLike> {
  selectedClass: number | '';
  selectedExam: number | '';
  marks: Record<string, string>;
  setMarks: React.Dispatch<React.SetStateAction<Record<string, string>>>;
  setStudents: React.Dispatch<React.SetStateAction<TStudent[]>>;
  setResultIds?: React.Dispatch<React.SetStateAction<Record<string, number | null>>>;
  patchCell: (payload: ResultCellPatchPayload) => Promise<ResultCellSubjectDTO>;
  fetchOverall: (classId: number, examTypeId: number) => Promise<OverallStudentSummary[]>;
  debounceMs?: number;
}

export function makeCellKey(studentId: number, subjectId: number, componentCode: string): string {
  return `${studentId}_${subjectId}_${componentCode}`;
}

export function useResultCellSaver<TStudent extends GridStudentLike>({
  selectedClass,
  selectedExam,
  marks,
  setMarks,
  setStudents,
  setResultIds,
  patchCell,
  fetchOverall,
  debounceMs = 1500,
}: UseResultCellSaverOptions<TStudent>) {
  const [cellStatuses, setCellStatuses] = useState<Record<string, CellSaveStatus>>({});
  const [cellErrors, setCellErrors] = useState<Record<string, string>>({});

  // Latest values accessible inside async continuations without stale closures
  const marksRef = useRef(marks);
  marksRef.current = marks;

  const cellStatusesRef = useRef(cellStatuses);
  cellStatusesRef.current = cellStatuses;

  const patchCellRef = useRef(patchCell);
  patchCellRef.current = patchCell;

  const fetchOverallRef = useRef(fetchOverall);
  fetchOverallRef.current = fetchOverall;

  const contextRef = useRef(`${selectedClass}_${selectedExam}`);
  contextRef.current = `${selectedClass}_${selectedExam}`;

  // Per-(student_id, subject_id) promise queue so same student+subject edits are sequential,
  // while different students/subjects run in parallel.
  const queuesRef = useRef<Record<string, Promise<void>>>({});
  const pendingCountsRef = useRef<Record<string, number>>({});
  const latestQueuedValueRef = useRef<Record<string, string>>({});
  const focusedCellsRef = useRef<Set<string>>(new Set());
  const savedTimersRef = useRef<Record<string, ReturnType<typeof setTimeout>>>({});
  const overallTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const overallSeqRef = useRef(0);

  // Reset transient per-cell tracking whenever selected class or exam changes
  useEffect(() => {
    setCellStatuses({});
    setCellErrors({});
    queuesRef.current = {};
    pendingCountsRef.current = {};
    latestQueuedValueRef.current = {};
    focusedCellsRef.current.clear();
    Object.values(savedTimersRef.current).forEach(clearTimeout);
    savedTimersRef.current = {};
    if (overallTimerRef.current) {
      clearTimeout(overallTimerRef.current);
      overallTimerRef.current = null;
    }
    overallSeqRef.current += 1;
  }, [selectedClass, selectedExam]);

  useEffect(() => {
    return () => {
      Object.values(savedTimersRef.current).forEach(clearTimeout);
      if (overallTimerRef.current) {
        clearTimeout(overallTimerRef.current);
      }
    };
  }, []);

  const scheduleOverallRefresh = useCallback(
    (classId: number, examTypeId: number) => {
      if (overallTimerRef.current) {
        clearTimeout(overallTimerRef.current);
      }
      const mySeq = ++overallSeqRef.current;
      const myContext = `${classId}_${examTypeId}`;

      overallTimerRef.current = setTimeout(async () => {
        overallTimerRef.current = null;
        try {
          const refreshed = await fetchOverallRef.current(classId, examTypeId);
          if (contextRef.current !== myContext || overallSeqRef.current !== mySeq) {
            return;
          }
          const byId = new Map(refreshed.map((s) => [s.student_id, s]));
          setStudents((prev) =>
            prev.map((student) => {
              const ov = byId.get(student.student_id);
              if (!ov) return student;
              return {
                ...student,
                total_obtained: ov.total_obtained,
                total_max: ov.total_max,
                percentage: ov.percentage,
                grade: ov.grade,
                result_status: ov.result_status,
                rank: ov.rank,
              };
            })
          );
        } catch {
          // Non-fatal background refresh failure; next save or reload updates overall summary.
        }
      }, debounceMs);
    },
    [debounceMs, setStudents]
  );

  const onCellFocus = useCallback((markKey: string) => {
    focusedCellsRef.current.add(markKey);
  }, []);

  const onCellBlur = useCallback((markKey: string) => {
    focusedCellsRef.current.delete(markKey);
  }, []);

  const setCellValidationError = useCallback(
    (markKey: string, typedValue: string, message: string) => {
      setMarks((prev) => ({ ...prev, [markKey]: typedValue }));
      setCellStatuses((prev) => ({ ...prev, [markKey]: 'error' }));
      setCellErrors((prev) => ({ ...prev, [markKey]: message }));
      toast.error(message);
    },
    [setMarks]
  );

  const commitCell = useCallback(
    (
      studentId: number,
      subjectId: number,
      componentCode: string,
      newValue: string
    ) => {
      if (!selectedClass || !selectedExam) return;

      const activeClass = selectedClass;
      const activeExam = selectedExam;
      const expectedContext = `${activeClass}_${activeExam}`;
      const markKey = makeCellKey(studentId, subjectId, componentCode);
      const queueKey = `${studentId}_${subjectId}`;
      const parsedToken = parseCellInputToken(newValue);

      if (!parsedToken.valid) {
        setCellValidationError(markKey, parsedToken.display, 'Enter a number, AB, or EX.');
        return;
      }

      const displayValue = parsedToken.display;
      // Keep the normalized typed value immediately in state
      setMarks((prev) => ({ ...prev, [markKey]: displayValue }));

      if (savedTimersRef.current[markKey]) {
        clearTimeout(savedTimersRef.current[markKey]);
        delete savedTimersRef.current[markKey];
      }

      pendingCountsRef.current[markKey] = (pendingCountsRef.current[markKey] ?? 0) + 1;
      latestQueuedValueRef.current[markKey] = displayValue;
      // Invalidate any in-flight debounced overall fetch started before this edit
      overallSeqRef.current += 1;

      setCellStatuses((prev) => ({ ...prev, [markKey]: 'saving' }));
      setCellErrors((prev) => {
        if (!(markKey in prev)) return prev;
        const next = { ...prev };
        delete next[markKey];
        return next;
      });

      const runTask = async () => {
        if (contextRef.current !== expectedContext) return;

        try {
          const updatedRow = await patchCellRef.current({
            student_id: studentId,
            subject_id: subjectId,
            exam_type_id: activeExam,
            component_code: componentCode,
            marks_obtained: parsedToken.marks_obtained,
            mark_status: parsedToken.mark_status,
          });

          pendingCountsRef.current[markKey] = Math.max(
            0,
            (pendingCountsRef.current[markKey] ?? 1) - 1
          );

          if (contextRef.current !== expectedContext) return;

          // Update resultIds for this student+subject only (if tracked)
          setResultIds?.((prev) => ({
            ...prev,
            [queueKey]: updatedRow.result_id ?? null,
          }));

          // Merge ONLY non-pending, non-focused, non-error component cells from server response
          setMarks((prev) => {
            let changed = false;
            const next = { ...prev };
            const serverValues = new Map(
              (updatedRow.components || []).map((c) => [
                c.component_code,
                formatServerCellValue(c),
              ])
            );

            // Sync all codes returned by server, and clear the edited code if cleared
            const codesToSync = new Set<string>([
              ...serverValues.keys(),
              ...(parsedToken.mark_status === 'ENTERED' && parsedToken.marks_obtained === null
                ? [componentCode]
                : []),
            ]);

            codesToSync.forEach((code) => {
              const k = makeCellKey(studentId, subjectId, code);
              if (
                (pendingCountsRef.current[k] ?? 0) > 0 ||
                focusedCellsRef.current.has(k) ||
                cellStatusesRef.current[k] === 'error'
              ) {
                return;
              }
              const sv = serverValues.get(code) ?? '';
              if ((next[k] ?? '') !== sv) {
                next[k] = sv;
                changed = true;
              }
            });
            return changed ? next : prev;
          });

          // Replace only this (studentId, subjectId) entry inside students
          setStudents((prev) =>
            prev.map((student) => {
              if (student.student_id !== studentId) return student;
              const normalizedSubj: GridSubjectRowLike = {
                subject_id: updatedRow.subject_id,
                subject_name: updatedRow.subject_name,
                components: (updatedRow.components || []).map((c) => ({
                  component_code: c.component_code,
                  marks_obtained: c.marks_obtained,
                  mark_status: c.mark_status,
                })),
                marks_obtained: updatedRow.marks_obtained,
                total_marks: updatedRow.total_marks,
                percentage: updatedRow.percentage,
                grade: updatedRow.grade,
                status: updatedRow.status,
                result_id: updatedRow.result_id,
              };
              const exists = student.subjects.some((s) => s.subject_id === subjectId);
              const existingSubj = exists
                ? student.subjects.find((s) => s.subject_id === subjectId)
                : undefined;
              const nextSubj: GridSubjectRowLike = {
                ...normalizedSubj,
                kind: existingSubj?.kind,
                group_id: existingSubj?.group_id,
              };
              const nextSubjects = exists
                ? student.subjects.map((s) =>
                    s.subject_id === subjectId ? nextSubj : s
                  )
                : [...student.subjects, nextSubj];
              const nextGroupResults = updatedRow.group_result
                ? {
                    ...(student.group_results || {}),
                    [String(updatedRow.group_result.group_id)]: updatedRow.group_result,
                  }
                : student.group_results;
              return { ...student, subjects: nextSubjects, group_results: nextGroupResults };
            })
          );

          if (
            (pendingCountsRef.current[markKey] ?? 0) === 0 &&
            latestQueuedValueRef.current[markKey] === displayValue
          ) {
            setCellStatuses((prev) => ({ ...prev, [markKey]: 'saved' }));
            savedTimersRef.current[markKey] = setTimeout(() => {
              delete savedTimersRef.current[markKey];
              setCellStatuses((prev) =>
                prev[markKey] === 'saved' ? { ...prev, [markKey]: 'idle' } : prev
              );
            }, 2000);
          }

          scheduleOverallRefresh(activeClass, activeExam);
        } catch (err) {
          pendingCountsRef.current[markKey] = Math.max(
            0,
            (pendingCountsRef.current[markKey] ?? 1) - 1
          );
          if (contextRef.current !== expectedContext) return;

          const message = getApiErrorMessage(err, 'Failed to save mark');
          toast.error(message);

          if (
            (pendingCountsRef.current[markKey] ?? 0) === 0 &&
            latestQueuedValueRef.current[markKey] === displayValue
          ) {
            // Keep typed value in marks; expose error border & retry
            setCellStatuses((prev) => ({ ...prev, [markKey]: 'error' }));
            setCellErrors((prev) => ({ ...prev, [markKey]: message }));
          }
        }
      };

      const prevQueue = queuesRef.current[queueKey] ?? Promise.resolve();
      queuesRef.current[queueKey] = prevQueue
        .catch(() => undefined)
        .then(runTask);
    },
    [
      selectedClass,
      selectedExam,
      setMarks,
      setStudents,
      setResultIds,
      setCellValidationError,
      scheduleOverallRefresh,
    ]
  );

  const retryCell = useCallback(
    (studentId: number, subjectId: number, componentCode: string) => {
      const markKey = makeCellKey(studentId, subjectId, componentCode);
      const currentVal = marksRef.current[markKey] ?? '';
      commitCell(studentId, subjectId, componentCode, currentVal);
    },
    [commitCell]
  );

  return {
    cellStatuses,
    cellErrors,
    commitCell,
    retryCell,
    setCellValidationError,
    onCellFocus,
    onCellBlur,
  };
}
