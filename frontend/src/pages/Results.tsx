import React, { useState, useEffect, useMemo, useRef, useId, useCallback } from 'react';
import { toast } from 'react-hot-toast';
import api from '../api';
import { resultApi, resultSchemesApi, ResultCellGroupDTO } from '../api/results';
import { getApiErrorMessage } from '../utils/apiError';
import { ResultComponentCell } from '../components/ResultComponentCell';
import {
  formatServerCellValue,
  makeCellKey,
  useResultCellSaver,
} from '../utils/useResultCellSaver';
import {
  Download,
  Check,
  Loader2,
  ChevronDown,
  AlertCircle,
  CheckCircle2,
  SlidersHorizontal,
  GraduationCap,
  Sparkles,
  Edit3,
  School,
  FileText,
} from 'lucide-react';

interface Class {
  id: number;
  class_name: string;
  division: string;
}

interface ExamType {
  id: number;
  name: string;
  weightage: number;
}

interface ComponentConfig {
  component_code: string;
  display_label: string;
  max_marks: number;
  display_order: number;
}

interface SubjectConfig {
  id: number;
  name: string;
  kind?: 'SCORED' | 'GRADE_ONLY';
  show_grade?: boolean;
  group_id?: number | null;
  components: ComponentConfig[];
}

interface GroupConfig {
  group_id: number;
  code: string;
  name_en: string;
  name_mr?: string | null;
  counts_in_total: boolean;
  counts_in_pass: boolean;
  pass_marks?: number | null;
  member_subject_ids: number[];
}

interface StudentSubjectData {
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

interface LayoutSubColumn {
  key: string;
  label: string;
  max_marks?: number;
  is_editable?: boolean;
  is_summary?: boolean;
}

interface LayoutColumnGroup {
  id: string;
  title: string;
  kind: 'subject' | 'group' | 'overall' | 'grade_only';
  subject_id?: number;
  group_id?: number;
  members?: {
    id: string;
    title: string;
    subject_id: number;
    sub_columns: LayoutSubColumn[];
  }[];
  summary_columns?: LayoutSubColumn[];
  sub_columns: LayoutSubColumn[];
}

interface ResultsLayout {
  read_only: boolean;
  is_derived: boolean;
  alias_of: { exam_type_id: number; exam_name: string } | null;
  not_configured_message: string | null;
  show_rank: boolean;
  show_result: boolean;
  show_remark: boolean;
  column_groups: LayoutColumnGroup[];
}

interface StudentResult {
  student_id: number;
  roll_no: string;
  name: string;
  total_obtained: number | null;
  total_max: number;
  percentage: number | null;
  grade: string | null;
  remark?: string | null;
  result_status: 'PASS' | 'FAIL' | 'INCOMPLETE' | null;
  rank: number | null;
  partial_source?: boolean;
  cells?: Record<string, string | number | null>;
  subjects: StudentSubjectData[];
  group_results?: Record<string, ResultCellGroupDTO>;
}

/* ─────────────────────────────────────────────────────────────────────────
   CUSTOM ACCESSIBLE DROPDOWN (unchanged)
   ───────────────────────────────────────────────────────────────────────── */
interface DropdownOption<T> {
  value: T;
  label: string;
}

interface CustomDropdownProps<T extends number | string> {
  id: string;
  label: string;
  options: DropdownOption<T>[];
  value: T | '';
  onChange: (val: T) => void;
  placeholder: string;
  icon?: React.ReactNode;
}

function CustomDropdown<T extends number | string>({
  id,
  label,
  options,
  value,
  onChange,
  placeholder,
  icon,
}: CustomDropdownProps<T>) {
  const [isOpen, setIsOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState<number>(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const listboxRef = useRef<HTMLUListElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const listboxId = useId();

  useEffect(() => {
    const handlePointerDown = (e: PointerEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    if (isOpen) {
      document.addEventListener('pointerdown', handlePointerDown);
    }
    return () => document.removeEventListener('pointerdown', handlePointerDown);
  }, [isOpen]);

  useEffect(() => {
    if (isOpen) {
      const idx = options.findIndex((opt) => opt.value === value);
      setHighlightedIndex(idx >= 0 ? idx : 0);
    }
  }, [isOpen, options, value]);

  useEffect(() => {
    if (isOpen && highlightedIndex >= 0 && listboxRef.current) {
      const item = listboxRef.current.children[highlightedIndex] as HTMLElement;
      if (item) item.scrollIntoView({ block: 'nearest' });
    }
  }, [highlightedIndex, isOpen]);

  const selectedOption = options.find((opt) => opt.value === value);

  const handleSelect = (val: T) => {
    onChange(val);
    setIsOpen(false);
    triggerRef.current?.focus();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!isOpen) setIsOpen(true);
      else setHighlightedIndex((prev) => (prev < options.length - 1 ? prev + 1 : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (!isOpen) setIsOpen(true);
      else setHighlightedIndex((prev) => (prev > 0 ? prev - 1 : options.length - 1));
    } else if (e.key === 'Home') {
      e.preventDefault();
      if (isOpen) setHighlightedIndex(0);
    } else if (e.key === 'End') {
      e.preventDefault();
      if (isOpen) setHighlightedIndex(options.length - 1);
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (isOpen) {
        if (highlightedIndex >= 0 && highlightedIndex < options.length) {
          handleSelect(options[highlightedIndex].value);
        }
      } else {
        setIsOpen(true);
      }
    } else if (e.key === 'Escape') {
      if (isOpen) {
        e.preventDefault();
        setIsOpen(false);
      }
    }
  };

  return (
    <div className="relative font-body" ref={containerRef}>
      <label
        htmlFor={id}
        className="block text-xs font-semibold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] mb-1.5"
      >
        <span className="flex items-center gap-1.5">
          {icon}
          <span>{label}</span>
        </span>
      </label>

      <button
        type="button"
        id={id}
        ref={triggerRef}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-controls={listboxId}
        onClick={() => setIsOpen((prev) => !prev)}
        onKeyDown={handleKeyDown}
        className={`
          w-full h-10 px-3.5 rounded-xl border text-left flex items-center justify-between
          transition-all duration-200 outline-hidden select-none cursor-pointer
          ${
            isOpen
              ? 'border-[#1769FF] dark:border-[#3B82F6] ring-2 ring-[#1769FF]/20 dark:ring-[#3B82F6]/25 bg-white dark:bg-[#161D29] shadow-xs'
              : 'border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#121A27] hover:border-blue-400/60 dark:hover:border-blue-500/60 hover:shadow-xs'
          }
          focus-visible:ring-2 focus-visible:ring-[#1769FF] dark:focus-visible:ring-[#3B82F6] focus-visible:border-transparent
        `}
      >
        <span className="truncate pr-2">
          {selectedOption ? (
            <span className="text-xs md:text-sm font-medium text-[#0F172A] dark:text-[#F8FAFC]">
              {selectedOption.label}
            </span>
          ) : (
            <span className="text-xs md:text-sm text-[#475569] dark:text-[#94A3B8] font-normal">
              {placeholder}
            </span>
          )}
        </span>

        <ChevronDown
          className={`w-4 h-4 shrink-0 text-[#475569] dark:text-[#94A3B8] transition-transform duration-200 ease-out ${
            isOpen ? 'rotate-180 text-[#1769FF] dark:text-[#3B82F6]' : ''
          }`}
          aria-hidden="true"
        />
      </button>

      {isOpen && (
        <ul
          id={listboxId}
          ref={listboxRef}
          role="listbox"
          tabIndex={-1}
          aria-activedescendant={
            highlightedIndex >= 0 ? `${id}-opt-${highlightedIndex}` : undefined
          }
          className="absolute left-0 right-0 top-full mt-1.5 z-50 max-h-60 overflow-y-auto rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-1.5 shadow-xl ring-1 ring-black/5 animate-dropdown-reveal"
        >
          {options.length === 0 ? (
            <li className="px-3 py-2 text-xs text-[#475569] dark:text-[#94A3B8] text-center italic">
              No options available
            </li>
          ) : (
            options.map((opt, idx) => {
              const isSelected = opt.value === value;
              const isHighlighted = idx === highlightedIndex;
              return (
                <li
                  key={String(opt.value)}
                  id={`${id}-opt-${idx}`}
                  role="option"
                  aria-selected={isSelected}
                  onMouseEnter={() => setHighlightedIndex(idx)}
                  onClick={() => handleSelect(opt.value)}
                  className={`
                    relative flex items-center justify-between px-3.5 py-2.5 rounded-lg text-xs md:text-sm cursor-pointer
                    transition-colors duration-150 select-none
                    ${
                      isSelected
                        ? 'bg-blue-50 dark:bg-blue-950/60 text-[#1769FF] dark:text-[#3B82F6] font-semibold'
                        : isHighlighted
                        ? 'bg-[#F1F5F9] dark:bg-[#161D29] text-[#0F172A] dark:text-[#F8FAFC]'
                        : 'text-[#0F172A] dark:text-[#F8FAFC]'
                    }
                  `}
                >
                  <span className="truncate pr-3 font-medium">{opt.label}</span>
                  {isSelected && (
                    <Check
                      className="w-4 h-4 shrink-0 text-[#1769FF] dark:text-[#3B82F6]"
                      aria-hidden="true"
                    />
                  )}
                </li>
              );
            })
          )}
        </ul>
      )}
    </div>
  );
}

/* ─────────────────────────────────────────────────────────────────────────
   DOWNLOAD EXCEL BUTTON (unchanged)
   ───────────────────────────────────────────────────────────────────────── */
interface DownloadButtonProps {
  onClick: () => void;
  disabled: boolean;
  downloading: boolean;
  downloadSuccess: boolean;
}

const DownloadExcelButton: React.FC<DownloadButtonProps> = ({
  onClick,
  disabled,
  downloading,
  downloadSuccess,
}) => {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled || downloading}
      aria-label="Download Excel spreadsheet"
      className={`
        group relative inline-flex items-center justify-center gap-2 h-10 px-4 rounded-xl
        font-heading text-xs font-semibold text-white select-none cursor-pointer
        transition-all duration-200 ease-out active:scale-[.98] shadow-xs
        focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-[#1769FF] dark:focus-visible:ring-[#3B82F6] focus-visible:ring-offset-2 dark:focus-visible:ring-offset-[#10151F]
        ${
          downloadSuccess
            ? 'bg-blue-600 dark:bg-blue-500 ring-2 ring-blue-300 dark:ring-blue-400'
            : 'bg-[#1769FF] hover:bg-[#0F5AE6] dark:bg-[#3B82F6] dark:hover:bg-[#2563EB] hover:shadow-md hover:shadow-blue-500/25 active:bg-[#0C4EC7]'
        }
        disabled:opacity-50 disabled:cursor-not-allowed disabled:pointer-events-none disabled:shadow-none
      `}
    >
      {downloading ? (
        <>
          <Loader2 className="w-4 h-4 animate-spin text-white shrink-0" />
          <span>Downloading..</span>
        </>
      ) : downloadSuccess ? (
        <>
          <Check className="w-4 h-4 text-white shrink-0 animate-fade-in" />
          <span className="animate-fade-in">Downloaded</span>
        </>
      ) : (
        <>
          <Download className="w-4 h-4 text-white shrink-0 transition-transform duration-200 ease-out group-hover:translate-y-0.5" />
          <span className="transition-colors duration-200">Download Excel</span>
        </>
      )}
    </button>
  );
};

/* ─────────────────────────────────────────────────────────────────────────
   DISPLAY BADGE HELPERS (no grade/pass/fail calculation)
   ───────────────────────────────────────────────────────────────────────── */
const getGradeBadgeStyle = (grade: string): string => {
  switch (grade) {
    case 'A':
    case 'A1':
    case 'A2':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200/80 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800/60';
    case 'B':
    case 'B1':
    case 'B2':
      return 'bg-blue-50 text-blue-700 border-blue-200/80 dark:bg-blue-950/50 dark:text-blue-300 dark:border-blue-800/60';
    case 'C':
    case 'C1':
    case 'C2':
      return 'bg-amber-50 text-amber-700 border-amber-200/80 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800/60';
    case 'D':
    case 'E':
      return 'bg-red-100 text-red-800 border-red-200 dark:bg-red-950/70 dark:text-red-300 dark:border-red-900/60';
    default:
      return 'bg-slate-100 text-[#475569] border-slate-200 dark:bg-[#161D29] dark:text-[#94A3B8] dark:border-[#253044]';
  }
};

const getResultStatusBadgeStyle = (status: string): string => {
  if (status === 'PASS') {
    return 'bg-emerald-50 text-emerald-700 border-emerald-200/80 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800/60';
  }
  if (status === 'FAIL') {
    return 'bg-red-100 text-red-800 border-red-200 dark:bg-red-950/70 dark:text-red-300 dark:border-red-900/60';
  }
  return 'bg-amber-50 text-amber-700 border-amber-200/80 dark:bg-amber-950/50 dark:text-amber-300 dark:border-amber-800/60';
};

/* ─────────────────────────────────────────────────────────────────────────
   MAIN RESULTS COMPONENT
   ───────────────────────────────────────────────────────────────────────── */
const Results: React.FC = () => {
  const [classes, setClasses] = useState<Class[]>([]);
  const [examTypes, setExamTypes] = useState<ExamType[]>([]);
  const [subjects, setSubjects] = useState<SubjectConfig[]>([]);
  const [groups, setGroups] = useState<GroupConfig[]>([]);
  const [students, setStudents] = useState<StudentResult[]>([]);
  const [showPassFail, setShowPassFail] = useState<boolean>(true);
  const [layout, setLayout] = useState<ResultsLayout | null>(null);
  const [marks, setMarks] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [downloadSuccess, setDownloadSuccess] = useState(false);
  const [selectedClass, setSelectedClass] = useState<number | ''>('');
  const [selectedExam, setSelectedExam] = useState<number | ''>('');
  const [academicYears, setAcademicYears] = useState<string[]>(['2025-26', '2026-27', '2027-28']);
  const [selectedAcademicYear, setSelectedAcademicYear] = useState<string>('2026-27');

  // Load classes
  useEffect(() => {
    const fetchClasses = async () => {
      try {
        const response = await api.get('/admin/classes/');
        setClasses(response.data);
      } catch (error) {
        toast.error(getApiErrorMessage(error, 'Failed to load classes'));
      }
    };
    fetchClasses();
  }, []);

  // Load exam types & academic years
  useEffect(() => {
    const fetchExamTypes = async () => {
      try {
        const [exRes, ayRes] = await Promise.all([
          api.get('/admin/exam-types/'),
          resultSchemesApi.academicYears().catch(() => null),
        ]);
        setExamTypes(exRes.data);
        if (ayRes) {
          if (ayRes.years?.length) setAcademicYears(ayRes.years);
          if (ayRes.current_year) setSelectedAcademicYear(ayRes.current_year);
        }
      } catch (error) {
        toast.error(getApiErrorMessage(error, 'Failed to load exam types'));
      }
    };
    fetchExamTypes();
  }, []);

  const reloadResults = async () => {
    if (!selectedClass || !selectedExam) return;
    const response = await api.get(
      `/admin/results/class/${selectedClass}/exam/${selectedExam}`,
      { params: selectedAcademicYear ? { academic_year: selectedAcademicYear } : undefined }
    );
    const data = response.data || {};
    const studentList: StudentResult[] = data.students || [];
    const subjectList: SubjectConfig[] = data.subjects || [];
    const groupList: GroupConfig[] = data.groups || [];

    setStudents(studentList);
    setSubjects(subjectList);
    setGroups(groupList);
    setShowPassFail(data.show_pass_fail !== false);
    setLayout(data.layout || null);

    const newMarks: Record<string, string> = {};

    for (const student of studentList) {
      for (const subj of student.subjects || []) {
        const comps = subj.components || [];
        for (const comp of comps) {
          const displayVal = formatServerCellValue(comp);
          if (displayVal !== '') {
            newMarks[`${student.student_id}_${subj.subject_id}_${comp.component_code}`] =
              displayVal;
          }
        }
      }
    }

    setMarks(newMarks);
  };

  // Load results when class and exam are selected
  useEffect(() => {
    if (!selectedClass || !selectedExam) {
      setStudents([]);
      setSubjects([]);
      setGroups([]);
      setShowPassFail(true);
      setLayout(null);
      setMarks({});
      return;
    }

    const fetchResults = async () => {
      setLoading(true);
      try {
        await reloadResults();
      } catch (error) {
        toast.error(getApiErrorMessage(error, 'Failed to load results'));
        setStudents([]);
        setSubjects([]);
      } finally {
        setLoading(false);
      }
    };
    fetchResults();
  }, [selectedClass, selectedExam, selectedAcademicYear]);

  const unconfiguredSubjects = useMemo(
    () => subjects.filter((s) => s.components.length === 0),
    [subjects]
  );

  const scoredSubjects = useMemo(
    () => subjects.filter((s) => s.kind !== 'GRADE_ONLY'),
    [subjects]
  );

  const gradeOnlySubjects = useMemo(
    () => subjects.filter((s) => s.kind === 'GRADE_ONLY'),
    [subjects]
  );

  type ScoredBlock =
    | { type: 'group'; group: GroupConfig; members: SubjectConfig[]; colSpan: number }
    | { type: 'single'; subject: SubjectConfig; colSpan: number };

  const scoredBlocks = useMemo<ScoredBlock[]>(() => {
    const groupById = new Map(groups.map((g) => [g.group_id, g]));
    const seenGroups = new Set<number>();
    const grpSummarySpan = 1;
    const out: ScoredBlock[] = [];
    for (const subj of scoredSubjects) {
      const gid = subj.group_id;
      if (gid && groupById.has(gid)) {
        if (seenGroups.has(gid)) continue;
        seenGroups.add(gid);
        const members = scoredSubjects.filter((s) => s.group_id === gid);
        const membersSpan = members.reduce(
          (sum, m) => sum + (m.components.length > 0 ? m.components.length + 1 : 1),
          0
        );
        out.push({
          type: 'group',
          group: groupById.get(gid)!,
          members,
          colSpan: membersSpan + grpSummarySpan,
        });
      } else {
        const gradeSpan = showPassFail && subj.show_grade !== false ? 1 : 0;
        out.push({
          type: 'single',
          subject: subj,
          colSpan: subj.components.length > 0 ? subj.components.length + 1 + gradeSpan : 1,
        });
      }
    }
    return out;
  }, [scoredSubjects, groups, showPassFail]);

  const hasGroups = groups.length > 0 && scoredBlocks.some((b) => b.type === 'group');
  const headerRowsCount = hasGroups ? 3 : 2;

  const fetchOverallAdmin = useCallback(async (classId: number, examTypeId: number) => {
    const response = await api.get(`/admin/results/class/${classId}/exam/${examTypeId}`, {
      params: selectedAcademicYear ? { academic_year: selectedAcademicYear } : undefined,
    });
    return (response.data?.students || []) as StudentResult[];
  }, [selectedAcademicYear]);

  const patchAdminCellWithYear = useCallback(
    (payload: Parameters<typeof resultApi.patchAdminCell>[0]) =>
      resultApi.patchAdminCell({
        ...payload,
        academic_year: selectedAcademicYear || undefined,
      }),
    [selectedAcademicYear]
  );

  const {
    cellStatuses,
    cellErrors,
    commitCell,
    retryCell,
    setCellValidationError,
    onCellFocus,
    onCellBlur,
  } = useResultCellSaver<StudentResult>({
    selectedClass,
    selectedExam,
    marks,
    setMarks,
    setStudents,
    patchCell: patchAdminCellWithYear,
    fetchOverall: fetchOverallAdmin,
  });

  const handleDownloadExcel = async () => {
    if (!selectedClass || !selectedExam) {
      toast.error('Please select both class and exam type');
      return;
    }
    try {
      setDownloading(true);
      const response = await api.get('/admin/results/export', {
        params: {
          class_id: selectedClass,
          exam_type_id: selectedExam,
          format: 'excel',
          academic_year: selectedAcademicYear || undefined,
        },
        responseType: 'blob',
      });
      const contentDisposition = response.headers['content-disposition'];
      const cleanStd = String(currentClassObj?.class_name || '').replace(/[^a-zA-Z0-9]/g, '');
      const cleanDiv = String(currentClassObj?.division || '').replace(/[^a-zA-Z0-9]/g, '');
      const cleanExam = String(currentExamObj?.name || 'Results').replace(/[^a-zA-Z0-9]/g, '');
      const cleanYear = String(selectedAcademicYear || '').replace(/[^a-zA-Z0-9-]/g, '');
      let filename = `Std${cleanStd}${cleanDiv || '_All'}_${cleanExam}${cleanYear ? `_${cleanYear}` : ''}.xlsx`;
      if (contentDisposition) {
        const match = contentDisposition.match(/filename="?([^";]+)"?/i);
        if (match && match[1]) filename = match[1].trim();
      }
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement('a');
      link.href = url;
      link.setAttribute('download', filename);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);

      setDownloadSuccess(true);
      setTimeout(() => setDownloadSuccess(false), 2400);
      toast.success(`File downloaded: ${filename}`);
    } catch (error: any) {
      console.error('Download error:', error);
      let message = getApiErrorMessage(error, 'Failed to download file');
      try {
        const blob = error.response?.data;
        if (blob && blob instanceof Blob) {
          const parsed = JSON.parse(await blob.text());
          message = getApiErrorMessage({ response: { data: parsed } }, 'Failed to download file');
        }
      } catch {
        // fallback to message resolved above
      }
      toast.error(message);
    } finally {
      setDownloading(false);
    }
  };

  const currentClassObj = classes.find((c) => c.id === selectedClass);
  const currentExamObj = examTypes.find((e) => e.id === selectedExam);

  return (
    <div className="space-y-6 md:space-y-7 animate-hero-enter">
      {/* PAGE HEADER */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E2E8F0] dark:border-[#253044] pb-5">
        <div>
          <h1 className="font-heading text-2xl md:text-3xl font-extrabold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            Review Results
          </h1>
          <p className="text-xs md:text-sm text-[#475569] dark:text-[#94A3B8] font-medium mt-1">
            View and edit student marks
          </p>
        </div>

        <div className="self-start sm:self-auto">
          <DownloadExcelButton
            onClick={handleDownloadExcel}
            disabled={!selectedClass || !selectedExam || loading}
            downloading={downloading}
            downloadSuccess={downloadSuccess}
          />
        </div>
      </div>

      {/* EXAM CONFIGURATION  */}
      <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 md:p-6 shadow-sm">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-50 dark:bg-blue-950/40 text-[#1769FF] dark:text-[#3B82F6] border border-blue-100 dark:border-blue-900/40">
              <SlidersHorizontal className="w-3.5 h-3.5" />
            </div>
            <h2 className="font-heading text-sm md:text-base font-bold text-[#0F172A] dark:text-[#F8FAFC]">
              Exam Configuration
            </h2>
          </div>
          <span className="text-[11px] font-medium text-[#475569] dark:text-[#94A3B8] hidden sm:inline-flex items-center gap-1">
            <Sparkles className="w-3 h-3 text-[#1769FF] dark:text-[#3B82F6]" />
            Select class and exam to load scores
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 md:gap-5 items-start">
          <CustomDropdown
            id="class-selector"
            label="Class"
            icon={<School className="w-3.5 h-3.5" />}
            placeholder="Select Class"
            options={classes.map((cls) => ({
              value: cls.id,
              label: `${cls.class_name} - Division ${cls.division}`,
            }))}
            value={selectedClass}
            onChange={(val) => setSelectedClass(val as number)}
          />

          <CustomDropdown
            id="exam-selector"
            label="Exam Type"
            icon={<GraduationCap className="w-3.5 h-3.5" />}
            placeholder="Select Exam"
            options={examTypes.map((exam) => ({
              value: exam.id,
              label: exam.name,
            }))}
            value={selectedExam}
            onChange={(val) => setSelectedExam(val as number)}
          />

          <CustomDropdown
            id="year-selector"
            label="Academic Year"
            icon={<FileText className="w-3.5 h-3.5" />}
            placeholder="Select Year"
            options={academicYears.map((yr) => ({
              value: yr,
              label: yr,
            }))}
            value={selectedAcademicYear}
            onChange={(val) => setSelectedAcademicYear(String(val))}
          />
        </div>
      </div>

      {/* EMPTY / LOADING / RESULTS */}
      {!selectedClass || !selectedExam ? (
        <div className="rounded-2xl border border-dashed border-[#CBD5E1] dark:border-[#253044] bg-white dark:bg-[#10151F] p-8 md:p-10 text-center animate-card-enter">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-50 dark:bg-blue-950/40 border border-blue-100 dark:border-blue-900/40 text-[#1769FF] dark:text-[#3B82F6] mx-auto mb-3 shadow-2xs">
            <FileText className="w-5 h-5" />
          </div>
          <h3 className="font-heading text-sm md:text-base font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            No results to display
          </h3>
          <p className="mt-1 text-xs md:text-sm text-[#475569] dark:text-[#94A3B8] max-w-sm mx-auto">
            Select a class and exam type to review student marks.
          </p>
        </div>
      ) : loading ? (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-10 text-center shadow-sm animate-card-enter">
          <Loader2 className="w-6 h-6 animate-spin text-[#1769FF] dark:text-[#3B82F6] mx-auto mb-2.5" />
          <p className="font-heading text-sm font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            Loading examination results...
          </p>
          <p className="text-xs text-[#475569] dark:text-[#94A3B8] mt-1">
            Fetching student score records for this exam
          </p>
        </div>
      ) : layout?.not_configured_message ? (
        <div className="rounded-2xl border border-dashed border-[#CBD5E1] dark:border-[#253044] bg-white dark:bg-[#10151F] p-8 md:p-10 text-center animate-card-enter">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200/80 dark:border-amber-900/40 text-amber-600 dark:text-amber-400 mx-auto mb-3 shadow-2xs">
            <AlertCircle className="w-5 h-5" />
          </div>
          <h3 className="font-heading text-sm md:text-base font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            {layout.not_configured_message}
          </h3>
        </div>
      ) : students.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[#CBD5E1] dark:border-[#253044] bg-white dark:bg-[#10151F] p-8 md:p-10 text-center animate-card-enter">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 dark:bg-amber-950/30 border border-amber-200/80 dark:border-amber-900/40 text-amber-600 dark:text-amber-400 mx-auto mb-3 shadow-2xs">
            <AlertCircle className="w-5 h-5" />
          </div>
          <h3 className="font-heading text-sm md:text-base font-bold text-[#0F172A] dark:text-[#F8FAFC]">
            No results found
          </h3>
          <p className="mt-1 text-xs md:text-sm text-[#475569] dark:text-[#94A3B8] max-w-md mx-auto">
            No student marks have been submitted yet for{' '}
            <span className="font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              {currentClassObj
                ? `${currentClassObj.class_name} - ${currentClassObj.division}`
                : 'this class'}
            </span>{' '}
            under{' '}
            <span className="font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
              {currentExamObj ? currentExamObj.name : 'this exam'}
            </span>
            .
          </p>
        </div>
      ) : (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] shadow-sm overflow-hidden animate-card-enter">
          {/* Context banner */}
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]/60">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-bold bg-white dark:bg-[#10151F] border border-[#E2E8F0] dark:border-[#253044] text-[#0F172A] dark:text-[#F8FAFC] shadow-2xs">
                {currentClassObj?.class_name} - Div {currentClassObj?.division}
              </span>
              <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-bold bg-blue-50 dark:bg-blue-950/50 border border-blue-100 dark:border-blue-900/50 text-[#1769FF] dark:text-[#3B82F6]">
                {currentExamObj?.name}
              </span>
              <span className="inline-flex items-center px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-50 dark:bg-emerald-950/50 border border-emerald-100 dark:border-emerald-900/50 text-emerald-700 dark:text-emerald-400">
                {students.length} {students.length === 1 ? 'Student' : 'Students'}
              </span>
            </div>

            <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#475569] dark:text-[#94A3B8]">
              {layout?.read_only ? (
                <span>
                  {layout.alias_of
                    ? `Annual result = ${layout.alias_of.exam_name} result (Read-only)`
                    : 'Read-only Annual summary'}
                </span>
              ) : (
                <>
                  <Edit3 className="w-3.5 h-3.5 text-[#1769FF] dark:text-[#3B82F6]" />
                  <span>Click any mark to edit & auto-save</span>
                </>
              )}
            </div>
          </div>

          {layout?.alias_of && (
            <div className="px-5 py-2.5 border-b border-blue-200 dark:border-blue-900/50 bg-blue-50/70 dark:bg-blue-950/30 text-xs font-semibold text-[#1769FF] dark:text-[#60A5FA]">
              Annual result = {layout.alias_of.exam_name} result
            </div>
          )}

          {/* Unconfigured subjects banner (hidden for derived / read-only Annual views) */}
          {!layout?.is_derived && !layout?.read_only && unconfiguredSubjects.length > 0 && (
            <div className="px-5 py-3 border-b border-amber-200 dark:border-amber-900/50 bg-amber-50 dark:bg-amber-950/30 text-xs text-amber-800 dark:text-amber-200">
              <span className="font-bold">Not configured: </span>
              {unconfiguredSubjects.map((s) => s.name).join(', ')}
              <span className="ml-1 opacity-80">
                — configure them under Max Marks Config.
              </span>
            </div>
          )}

          {/* Table */}
          {layout?.read_only && layout.column_groups.length > 0 ? (
            <div className="overflow-x-auto">
              {(() => {
                const colGroups = layout.column_groups;
                const hasMemberGroups = colGroups.some((g) => g.members && g.members.length > 0);
                const flatSubs = colGroups.flatMap((g) => g.sub_columns);
                const headerRows = hasMemberGroups ? 3 : 2;
                return (
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                        <th
                          rowSpan={headerRows}
                          className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] sticky left-0 z-20 bg-[#F8FAFC] dark:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] w-20 min-w-20"
                        >
                          Roll No
                        </th>
                        <th
                          rowSpan={headerRows}
                          className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] sticky left-20 z-20 bg-[#F8FAFC] dark:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] min-w-44 shadow-xs"
                        >
                          Student
                        </th>
                        {colGroups.map((g) => (
                          <th
                            key={g.id}
                            colSpan={g.sub_columns.length}
                            rowSpan={hasMemberGroups && (!g.members || g.members.length === 0) ? 2 : 1}
                            className={`px-3 py-2.5 text-xs font-bold uppercase tracking-wider text-center border-r border-[#E2E8F0] dark:border-[#253044] ${
                              g.kind === 'group'
                                ? 'text-[#1769FF] dark:text-[#3B82F6] bg-blue-50/40 dark:bg-blue-950/20'
                                : 'text-[#475569] dark:text-[#94A3B8]'
                            }`}
                          >
                            {g.title}
                          </th>
                        ))}
                      </tr>
                      {hasMemberGroups && (
                        <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                          {colGroups.map((g) => {
                            if (!g.members || g.members.length === 0) return null;
                            return (
                              <React.Fragment key={`mid-${g.id}`}>
                                {g.members.map((m) => (
                                  <th
                                    key={m.id}
                                    colSpan={m.sub_columns.length}
                                    className="px-2 py-2 text-[11px] font-bold text-[#475569] dark:text-[#94A3B8] text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                                  >
                                    {m.title}
                                  </th>
                                ))}
                                {g.summary_columns && g.summary_columns.length > 0 && (
                                  <th
                                    colSpan={g.summary_columns.length}
                                    className="px-2 py-2 text-[11px] font-bold text-[#1769FF] text-center border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/40 dark:bg-blue-950/20"
                                  >
                                    Group Total
                                  </th>
                                )}
                              </React.Fragment>
                            );
                          })}
                        </tr>
                      )}
                      <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                        {flatSubs.map((sc) => (
                          <th
                            key={sc.key}
                            className={`px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044] ${
                              sc.is_summary
                                ? 'text-[#1769FF] dark:text-[#3B82F6] bg-blue-50/30 dark:bg-blue-950/10'
                                : 'text-[#475569] dark:text-[#94A3B8]'
                            }`}
                          >
                            <div className="truncate">{sc.label}</div>
                            {sc.max_marks !== undefined && (
                              <div className="text-[9px] font-mono font-normal text-slate-400">
                                /{sc.max_marks}
                              </div>
                            )}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
                      {students.map((student) => (
                        <tr
                          key={student.student_id}
                          className="group hover:bg-blue-50/40 dark:hover:bg-blue-950/20 transition-colors"
                        >
                          <td className="px-4 py-2 text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] sticky left-0 z-10 bg-white dark:bg-[#10151F] border-r border-[#E2E8F0] dark:border-[#253044]">
                            {student.roll_no}
                          </td>
                          <td className="px-4 py-2 text-xs md:text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC] sticky left-20 z-10 bg-white dark:bg-[#10151F] border-r border-[#E2E8F0] dark:border-[#253044] shadow-xs">
                            <div>{student.name}</div>
                            {student.partial_source && (
                              <span className="inline-block mt-0.5 px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-semibold">
                                1 semester only
                              </span>
                            )}
                          </td>
                          {flatSubs.map((sc) => {
                            const val = student.cells?.[sc.key];
                            const isGradeCol = sc.key.endsWith(':grade');
                            const isResultCol = sc.key.endsWith(':result');
                            return (
                              <td
                                key={sc.key}
                                className={`px-2 py-2 text-center text-xs border-r border-[#E2E8F0] dark:border-[#253044] ${
                                  sc.is_summary
                                    ? 'font-bold text-[#0F172A] dark:text-[#F8FAFC] bg-blue-50/20 dark:bg-blue-950/10'
                                    : 'text-[#0F172A] dark:text-[#F8FAFC]'
                                }`}
                              >
                                {val === null || val === undefined || val === '' ? (
                                  <span className="text-slate-400">-</span>
                                ) : isGradeCol ? (
                                  <span
                                    className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getGradeBadgeStyle(
                                      String(val)
                                    )}`}
                                  >
                                    {val}
                                  </span>
                                ) : isResultCol ? (
                                  <span
                                    className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getResultStatusBadgeStyle(
                                      String(val)
                                    )}`}
                                  >
                                    {val}
                                  </span>
                                ) : sc.key === 'overall:percentage' ? (
                                  `${val}%`
                                ) : (
                                  String(val)
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                );
              })()}
            </div>
          ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] sticky left-0 z-20 bg-[#F8FAFC] dark:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] w-20 min-w-20"
                  >
                    Roll No
                  </th>
                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] sticky left-20 z-20 bg-[#F8FAFC] dark:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] min-w-44 shadow-xs"
                  >
                    Student
                  </th>

                  {scoredBlocks.map((blk) =>
                    blk.type === 'group' ? (
                      <th
                        key={`grp-${blk.group.group_id}`}
                        colSpan={blk.colSpan}
                        className="px-3 py-2.5 text-xs font-bold uppercase tracking-wider text-[#1769FF] dark:text-[#3B82F6] text-center border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/40 dark:bg-blue-950/20"
                      >
                        {blk.group.name_en}
                      </th>
                    ) : (
                      <th
                        key={blk.subject.id}
                        colSpan={blk.colSpan}
                        rowSpan={hasGroups ? 2 : 1}
                        className="px-3 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                      >
                        {blk.subject.name}
                      </th>
                    )
                  )}

                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-24 border-r border-[#E2E8F0] dark:border-[#253044]"
                  >
                    Total
                  </th>
                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-20 border-r border-[#E2E8F0] dark:border-[#253044]"
                  >
                    %
                  </th>
                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-20 border-r border-[#E2E8F0] dark:border-[#253044]"
                  >
                    Grade
                  </th>
                  {showPassFail && (
                    <th
                      rowSpan={headerRowsCount}
                      className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-24 border-r border-[#E2E8F0] dark:border-[#253044]"
                    >
                      Result
                    </th>
                  )}
                  <th
                    rowSpan={headerRowsCount}
                    className="px-4 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                  >
                    Rank
                  </th>

                  {gradeOnlySubjects.map((subj) => (
                    <th
                      key={`go-top-${subj.id}`}
                      colSpan={(subj.components.length > 0 ? subj.components.length : 1) + (showPassFail ? 1 : 0)}
                      rowSpan={hasGroups ? 2 : 1}
                      className="px-3 py-3 text-xs font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                    >
                      {subj.name}
                    </th>
                  ))}
                </tr>

                {hasGroups && (
                  <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                    {scoredBlocks.map((blk) => {
                      if (blk.type !== 'group') return null;
                      return (
                        <React.Fragment key={`grp-mid-${blk.group.group_id}`}>
                          {blk.members.map((m) => (
                            <th
                              key={`grp-m-${m.id}`}
                              colSpan={m.components.length > 0 ? m.components.length + 1 : 1}
                              className="px-2 py-2 text-[11px] font-bold text-[#475569] dark:text-[#94A3B8] text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                            >
                              {m.name}
                            </th>
                          ))}
                          <th
                            colSpan={1}
                            className="px-2 py-2 text-[11px] font-bold text-[#1769FF] dark:text-[#3B82F6] text-center border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/40 dark:bg-blue-950/20"
                          >
                            Group Total
                          </th>
                        </React.Fragment>
                      );
                    })}
                  </tr>
                )}

                <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                  {scoredBlocks.map((blk) => {
                    if (blk.type === 'group') {
                      return (
                        <React.Fragment key={`grp-sub-${blk.group.group_id}`}>
                          {blk.members.map((subj) =>
                            subj.components.length === 0 ? (
                              <th
                                key={`${subj.id}-na`}
                                className="px-2 py-2 text-[10px] font-medium italic text-slate-400 dark:text-slate-500 text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                              >
                                Not configured
                              </th>
                            ) : (
                              <React.Fragment key={subj.id}>
                                {subj.components.map((c) => (
                                  <th
                                    key={`${subj.id}-${c.component_code}`}
                                    className="px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                                  >
                                    <div className="truncate">{c.display_label}</div>
                                    <div className="text-[9px] font-mono font-normal text-slate-400 dark:text-slate-500">
                                      /{c.max_marks}
                                    </div>
                                  </th>
                                ))}
                                <th
                                  key={`${subj.id}-sub`}
                                  className="px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-[#1769FF] dark:text-[#3B82F6] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                                >
                                  एकूण
                                </th>
                              </React.Fragment>
                            )
                          )}
                          <th className="px-2 py-2 text-[10px] font-bold uppercase text-[#1769FF] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/40 dark:bg-blue-950/20">
                            Total
                          </th>
                        </React.Fragment>
                      );
                    }
                    const subj = blk.subject;
                    if (subj.components.length === 0) {
                      return (
                        <th
                          key={`${subj.id}-na`}
                          className="px-2 py-2 text-[10px] font-medium italic text-slate-400 dark:text-slate-500 text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                        >
                          Not configured
                        </th>
                      );
                    }
                    return (
                      <React.Fragment key={subj.id}>
                        {subj.components.map((c) => (
                          <th
                            key={`${subj.id}-${c.component_code}`}
                            className="px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-[#475569] dark:text-[#94A3B8] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                          >
                            <div className="truncate">{c.display_label}</div>
                            <div className="text-[9px] font-mono font-normal text-slate-400 dark:text-slate-500">
                              /{c.max_marks}
                            </div>
                          </th>
                        ))}
                        <th
                          key={`${subj.id}-sub`}
                          className="px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-[#1769FF] dark:text-[#3B82F6] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                        >
                          एकूण
                        </th>
                        {showPassFail && subj.show_grade !== false && (
                          <th
                            key={`${subj.id}-grd`}
                            className="px-2 py-2 text-[10px] font-bold uppercase tracking-wider text-[#1769FF] dark:text-[#3B82F6] text-center min-w-14 border-r border-[#E2E8F0] dark:border-[#253044]"
                          >
                            Grade
                          </th>
                        )}
                      </React.Fragment>
                    );
                  })}

                  {gradeOnlySubjects.map((subj) => (
                    <React.Fragment key={`go-sub-${subj.id}`}>
                      {subj.components.length === 0 ? (
                        <th className="px-2 py-2 text-[10px] font-medium italic text-slate-400 text-center border-r border-[#E2E8F0] dark:border-[#253044]">
                          —
                        </th>
                      ) : (
                        subj.components.map((c) => (
                          <th
                            key={`${subj.id}-${c.component_code}`}
                            className="px-2 py-2 text-[10px] font-bold uppercase text-[#475569] dark:text-[#94A3B8] text-center min-w-16 border-r border-[#E2E8F0] dark:border-[#253044]"
                          >
                            <div className="truncate">{c.display_label}</div>
                            <div className="text-[9px] font-mono font-normal text-slate-400">
                              /{c.max_marks}
                            </div>
                          </th>
                        ))
                      )}
                      {showPassFail && (
                        <th className="px-2 py-2 text-[10px] font-bold uppercase text-[#1769FF] text-center min-w-14 border-r border-[#E2E8F0] dark:border-[#253044]">
                          Grade
                        </th>
                      )}
                    </React.Fragment>
                  ))}
                </tr>
              </thead>

              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
                {students.map((student, index) => {
                  const hasAny = student.total_obtained !== null && student.total_obtained !== undefined;
                  const renderSubjectPartCells = (subj: SubjectConfig, includeSubtotal = true, includeGrade = false) => {
                    if (subj.components.length === 0) {
                      return (
                        <td
                          key={`${subj.id}-na`}
                          className="px-2 py-2 text-center text-slate-300 dark:text-slate-600 border-r border-[#E2E8F0] dark:border-[#253044]"
                        >
                          —
                        </td>
                      );
                    }
                    const subjData = student.subjects.find((s) => s.subject_id === subj.id);
                    const subtotal = subjData?.marks_obtained ?? null;
                    return (
                      <React.Fragment key={subj.id}>
                        {subj.components.map((c) => {
                          const key = makeCellKey(student.student_id, subj.id, c.component_code);
                          return (
                            <td
                              key={`${subj.id}-${c.component_code}`}
                              className="px-1.5 py-1.5 text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                            >
                              <ResultComponentCell
                                value={marks[key] ?? ''}
                                maxMarks={c.max_marks}
                                status={cellStatuses[key]}
                                errorMessage={cellErrors[key]}
                                onCellFocus={() => onCellFocus(key)}
                                onCellBlur={() => onCellBlur(key)}
                                onCommit={(val) =>
                                  commitCell(student.student_id, subj.id, c.component_code, val)
                                }
                                onValidationError={(typed, msg) =>
                                  setCellValidationError(key, typed, msg)
                                }
                                onRetry={() =>
                                  retryCell(student.student_id, subj.id, c.component_code)
                                }
                              />
                            </td>
                          );
                        })}
                        {includeSubtotal && (
                          <td
                            key={`${subj.id}-sub`}
                            className="px-2 py-2 text-center text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/30 dark:bg-blue-950/10"
                          >
                            {subtotal !== null ? subtotal : '—'}
                          </td>
                        )}
                        {includeGrade && (
                          <td
                            key={`${subj.id}-grd`}
                            className="px-2 py-2 text-center border-r border-[#E2E8F0] dark:border-[#253044]"
                          >
                            {subjData?.grade ? (
                              <span
                                className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getGradeBadgeStyle(
                                  subjData.grade
                                )}`}
                              >
                                {subjData.grade}
                              </span>
                            ) : (
                              <span className="text-[#475569] text-xs">—</span>
                            )}
                          </td>
                        )}
                      </React.Fragment>
                    );
                  };

                  return (
                    <tr
                      key={student.student_id}
                      className="group hover:bg-blue-50/40 dark:hover:bg-blue-950/20 transition-colors duration-150 animate-card-enter"
                      style={{ animationDelay: `${Math.min(index * 25, 400)}ms` }}
                    >
                      <td className="px-4 py-2 text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] sticky left-0 z-10 bg-white dark:bg-[#10151F] group-hover:bg-blue-50/40 dark:group-hover:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] transition-colors">
                        {student.roll_no}
                      </td>
                      <td className="px-4 py-2 text-xs md:text-sm font-semibold text-[#0F172A] dark:text-[#F8FAFC] sticky left-20 z-10 bg-white dark:bg-[#10151F] group-hover:bg-blue-50/40 dark:group-hover:bg-[#161D29] border-r border-[#E2E8F0] dark:border-[#253044] transition-colors shadow-xs">
                        {student.name}
                      </td>

                      {scoredBlocks.map((blk) => {
                        if (blk.type === 'group') {
                          const grpRes = student.group_results?.[String(blk.group.group_id)];
                          return (
                            <React.Fragment key={`grp-row-${blk.group.group_id}`}>
                              {blk.members.map((m) => renderSubjectPartCells(m, true))}
                              <td className="px-2 py-2 text-center text-xs font-extrabold text-[#1769FF] border-r border-[#E2E8F0] dark:border-[#253044] bg-blue-50/40 dark:bg-blue-950/20">
                                {grpRes && grpRes.marks_obtained !== null && grpRes.marks_obtained !== undefined
                                  ? grpRes.marks_obtained
                                  : '—'}
                              </td>
                            </React.Fragment>
                          );
                        }
                        return renderSubjectPartCells(
                          blk.subject,
                          true,
                          showPassFail && blk.subject.show_grade !== false
                        );
                      })}

                      <td className="px-3 py-2 text-center text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] border-r border-[#E2E8F0] dark:border-[#253044] font-heading">
                        {hasAny ? (
                          <span>
                            {student.total_obtained}{' '}
                            <span className="text-[#475569] dark:text-[#94A3B8] font-normal">
                              / {student.total_max}
                            </span>
                          </span>
                        ) : (
                          <span className="text-[#475569] dark:text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-center text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] border-r border-[#E2E8F0] dark:border-[#253044] font-heading">
                        {student.percentage !== null && student.percentage !== undefined ? (
                          `${student.percentage}%`
                        ) : (
                          <span className="text-[#475569] dark:text-[#94A3B8]">—</span>
                        )}
                      </td>
                      <td className="px-3 py-2 text-center border-r border-[#E2E8F0] dark:border-[#253044]">
                        {student.grade ? (
                          <span
                            className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getGradeBadgeStyle(
                              student.grade
                            )}`}
                          >
                            {student.grade}
                          </span>
                        ) : (
                          <span className="text-[#475569] dark:text-[#94A3B8] text-xs">—</span>
                        )}
                      </td>
                      {showPassFail && (
                        <td className="px-3 py-2 text-center border-r border-[#E2E8F0] dark:border-[#253044]">
                          {student.result_status ? (
                            <span
                              className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getResultStatusBadgeStyle(
                                student.result_status
                              )}`}
                            >
                              {student.result_status}
                            </span>
                          ) : (
                            <span className="text-[#475569] dark:text-[#94A3B8] text-xs">—</span>
                          )}
                        </td>
                      )}
                      <td className="px-3 py-2 text-center text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC] font-heading border-r border-[#E2E8F0] dark:border-[#253044]">
                        {student.rank !== null && student.rank !== undefined ? student.rank : '—'}
                      </td>

                      {gradeOnlySubjects.map((subj) => {
                        const subjData = student.subjects.find((s) => s.subject_id === subj.id);
                        return (
                          <React.Fragment key={`go-cell-${subj.id}`}>
                            {renderSubjectPartCells(subj, false)}
                            {showPassFail && (
                              <td className="px-2 py-2 text-center border-r border-[#E2E8F0] dark:border-[#253044]">
                                {subjData?.grade ? (
                                  <span
                                    className={`inline-flex items-center justify-center px-2 py-0.5 rounded-md text-xs font-bold border ${getGradeBadgeStyle(
                                      subjData.grade
                                    )}`}
                                  >
                                    {subjData.grade}
                                  </span>
                                ) : (
                                  <span className="text-[#475569] text-xs">—</span>
                                )}
                              </td>
                            )}
                          </React.Fragment>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          )}
        </div>
      )}
    </div>
  );
};

export default Results;
