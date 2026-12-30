import React, { useEffect, useMemo, useRef, useState } from 'react';
import { toast } from 'react-hot-toast';
import { useTranslation } from 'react-i18next';
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  CheckCircle2,
  Copy,
  Layers,
  Loader2,
  Play,
  Plus,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Trash2,
} from 'lucide-react';
import api from '../../api';
import { getApiErrorMessage } from '../../utils/apiError';
import { buildExamSummary } from '../../utils/schemeSummary';
import {
  ExamType,
  FinalResultConfigPayload,
  GradeBandDTO,
  GradingScaleDTO,
  ResultSchemeDetailDTO,
  ResultSchemeSummaryDTO,
  SchemeComponentDTO,
  SchemeExamDTO,
  SchemeSubjectDTO,
  SchemeSubjectGroupDTO,
  StandardSubjectItem,
  SubjectCoverageItem,
  gradingScalesApi,
  isUnitExam,
  resultApi,
  resultSchemesApi,
} from '../../api/results';

interface SchoolClassItem {
  id: number;
  class_name: string;
  division: string;
}

type PartTemplateKey = 'MAIN' | 'ACTIVITY' | 'SINGLE' | 'NONE' | 'CUSTOM';

interface DraftPart {
  code: string;
  display_label: string;
  max_marks: string;
  display_order: number;
}

interface DraftSubjectRow {
  subject_id: number;
  subject_name: string;
  code: string;
  divisions: string[];
  unassignedWarning: boolean;
  template: PartTemplateKey;
  parts: DraftPart[];
  counts_in_total: boolean;
  counts_in_pass: boolean;
  show_grade: boolean;
  slot_code: string;
  pass_marks: string;
  kind: 'SCORED' | 'GRADE_ONLY';
  grade_scale_id: number | null;
  group_id: number | null;
  display_order: number;
}

const STANDARDS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'];
const FALLBACK_ACADEMIC_YEARS = ['2025-26', '2026-27', '2027-28', '2028-29', '2029-30'];

const MAIN_CODE_ORDER: Record<string, number> = {
  MAR: 1,
  HIN: 2,
  SAN: 3,
  ENG: 4,
  MATH: 5,
  PRAB: 6,
  ASJ: 7,
  SCI: 8,
  'S-SCI': 9,
  MATH1: 10,
  MATH2: 11,
  SCI1: 12,
  SCI2: 13,
  HIST: 14,
  GEOG: 15,
};

const ACTIVITY_CODE_ORDER: Record<string, number> = {
  KALAA: 16,
  DRAW: 17,
  KARY: 18,
  SHAR: 19,
};

const GRADE_ONLY_CODE_ORDER: Record<string, number> = {
  WS: 200,
  RSP: 201,
  PE: 202,
};

const ACTIVITY_CODES = new Set(['KALAA', 'KARY', 'SHAR', 'DRAW']);
const STD9_GRADE_ONLY_CODES = new Set(['WS', 'RSP', 'PE']);

const PART_TEMPLATES: Record<'MAIN' | 'ACTIVITY' | 'SINGLE', Omit<DraftPart, 'max_marks'>[]> = {
  MAIN: [
    { code: 'AKARIKH', display_label: 'आकारिक / Akarik', display_order: 1 },
    { code: 'ORAL', display_label: 'तोंडी / Oral', display_order: 2 },
    { code: 'WRITTEN', display_label: 'लेखी / Written', display_order: 3 },
  ],
  ACTIVITY: [
    { code: 'PRACTICAL', display_label: 'प्रात्यक्षिक / Practical', display_order: 1 },
    { code: 'ACTIVITY', display_label: 'कृती/उपक्रम / Activity', display_order: 2 },
  ],
  SINGLE: [{ code: 'TOTAL', display_label: 'एकूण / Total', display_order: 1 }],
};

const STD_A1_D_BANDS: GradeBandDTO[] = [
  { grade: 'A1', min_value: 91, remark: null, is_fail: false, sort_order: 1 },
  { grade: 'A2', min_value: 81, remark: null, is_fail: false, sort_order: 2 },
  { grade: 'B1', min_value: 71, remark: null, is_fail: false, sort_order: 3 },
  { grade: 'B2', min_value: 61, remark: null, is_fail: false, sort_order: 4 },
  { grade: 'C1', min_value: 51, remark: null, is_fail: false, sort_order: 5 },
  { grade: 'C2', min_value: 41, remark: null, is_fail: false, sort_order: 6 },
  { grade: 'D', min_value: 0, remark: null, is_fail: false, sort_order: 7 },
];

const STD_A_E_BANDS: GradeBandDTO[] = [
  { grade: 'A', min_value: 75, remark: 'Excellent', is_fail: false, sort_order: 1 },
  { grade: 'B', min_value: 60, remark: 'Very Good', is_fail: false, sort_order: 2 },
  { grade: 'C', min_value: 50, remark: 'Good', is_fail: false, sort_order: 3 },
  { grade: 'D', min_value: 35, remark: 'Average', is_fail: false, sort_order: 4 },
  { grade: 'E', min_value: 0, remark: 'Unsatisfactory', is_fail: true, sort_order: 5 },
];

const STD_9_10_UNIT_BANDS: GradeBandDTO[] = [
  { grade: 'A', min_value: 75, remark: 'Excellent', is_fail: false, sort_order: 1 },
  { grade: 'B', min_value: 60, remark: 'Very Good', is_fail: false, sort_order: 2 },
  { grade: 'C', min_value: 49, remark: 'Good', is_fail: false, sort_order: 3 },
  { grade: 'D', min_value: 35, remark: 'Average', is_fail: false, sort_order: 4 },
  { grade: 'E', min_value: 0, remark: 'Unsatisfactory', is_fail: false, sort_order: 5 },
];

const WS_50_BANDS: GradeBandDTO[] = [
  { grade: 'A', min_value: 30, remark: null, is_fail: false, sort_order: 1 },
  { grade: 'B', min_value: 23, remark: null, is_fail: false, sort_order: 2 },
  { grade: 'C', min_value: 18, remark: null, is_fail: false, sort_order: 3 },
  { grade: 'D', min_value: 0, remark: null, is_fail: false, sort_order: 4 },
];

const ACTIVITY_100_BANDS: GradeBandDTO[] = [
  { grade: 'A', min_value: 60, remark: null, is_fail: false, sort_order: 1 },
  { grade: 'B', min_value: 45, remark: null, is_fail: false, sort_order: 2 },
  { grade: 'C', min_value: 35, remark: null, is_fail: false, sort_order: 3 },
  { grade: 'D', min_value: 0, remark: null, is_fail: false, sort_order: 4 },
];

const DERIVED_METHODS = [
  { value: 'WEIGHTED_PERCENT', label: 'Weighted percent' },
  { value: 'BEST_OF_N', label: 'Best of N' },
  { value: 'LATEST', label: 'Latest' },
  { value: 'MAX', label: 'Maximum' },
  { value: 'NORMALIZED_AVERAGE', label: 'Normalized average' },
  { value: 'AVERAGE_MARKS', label: 'Average of marks' },
  { value: 'SUM_MARKS', label: 'Sum of marks' },
];

const ROUNDING_MODES = ['HALF_UP', 'HALF_EVEN', 'UP', 'DOWN'] as const;
const MISSING_POLICIES = [
  { value: 'USE_AVAILABLE', label: 'Use available semesters' },
  { value: 'TREAT_AS_ZERO', label: 'Treat missing as zero' },
  { value: 'BLOCK', label: 'Block until all entered' },
] as const;

const normName = (name: string) => name.trim().toLowerCase().replace(/\s+/g, ' ');

const isAnnualName = (name: string) => {
  const n = normName(name);
  return n === 'annual' || n === 'final';
};

const isSem1Name = (name: string) => {
  const n = normName(name);
  return n === 'semester 1' || n === 'sem 1' || n === 'sem i' || n === 'semester i';
};

const isSem2Name = (name: string) => {
  const n = normName(name);
  return n === 'semester 2' || n === 'sem 2' || n === 'sem ii' || n === 'semester ii';
};

const examSortRank = (name: string) => {
  const n = normName(name);
  if (n === 'unit test 1' || n === 'ut 1' || n === 'unit test i') return 1;
  if (n === 'unit test 2' || n === 'ut 2' || n === 'unit test ii') return 2;
  if (isSem1Name(name)) return 3;
  if (isSem2Name(name)) return 4;
  if (isAnnualName(name)) return 99;
  return 50;
};

const subjectSortKey = (
  code: string,
  _name: string,
  id: number,
  kind?: 'SCORED' | 'GRADE_ONLY'
): [number, number] => {
  const cu = (code || '').trim().toUpperCase();
  if (kind === 'GRADE_ONLY') {
    return [GRADE_ONLY_CODE_ORDER[cu] ?? 250, id];
  }
  const rank =
    MAIN_CODE_ORDER[cu] ?? ACTIVITY_CODE_ORDER[cu] ?? GRADE_ONLY_CODE_ORDER[cu] ?? 100;
  return [rank, id];
};

const isMiddleStd = (standard?: string): boolean =>
  ['6', '7', '8'].includes((standard || '').trim());

const defaultTemplateForCode = (
  code: string,
  standard?: string,
  examObj?: { name?: string | null; category?: string | null } | null
): 'MAIN' | 'ACTIVITY' | 'SINGLE' | 'NONE' => {
  const cu = (code || '').trim().toUpperCase();
  const isUnit = examObj ? isUnitExam(examObj) : false;
  if (STD9_GRADE_ONLY_CODES.has(cu) && (standard || '').trim() === '9') {
    return isUnit ? 'NONE' : 'SINGLE';
  }
  if (ACTIVITY_CODES.has(cu)) {
    if (isUnit) return 'NONE';
    return isMiddleStd(standard) ? 'SINGLE' : 'ACTIVITY';
  }
  return isUnit ? 'SINGLE' : 'MAIN';
};

const defaultCountsInPassForCode = (code: string, standard?: string): boolean => {
  const cu = (code || '').trim().toUpperCase();
  return !(isMiddleStd(standard) && ACTIVITY_CODES.has(cu));
};

const detectTemplate = (
  parts: { code: string }[],
  fallbackCode: string,
  standard?: string,
  examObj?: { name?: string | null; category?: string | null } | null,
  examHasAnySavedParts = false
): PartTemplateKey => {
  if (parts.length === 0) {
    return examHasAnySavedParts
      ? 'NONE'
      : defaultTemplateForCode(fallbackCode, standard, examObj);
  }
  const codes = new Set(parts.map((p) => p.code.trim().toUpperCase()));
  if (parts.length === 3 && codes.has('AKARIKH') && codes.has('ORAL') && codes.has('WRITTEN')) {
    return 'MAIN';
  }
  if (parts.length === 2 && codes.has('PRACTICAL') && codes.has('ACTIVITY')) {
    return 'ACTIVITY';
  }
  if (parts.length === 1 && codes.has('TOTAL')) {
    return 'SINGLE';
  }
  return 'CUSTOM';
};

const hasA1ToDScale = (scales: GradingScaleDTO[]): boolean => {
  const required = new Map([
    ['A1', 91],
    ['A2', 81],
    ['B1', 71],
    ['B2', 61],
    ['C1', 51],
    ['C2', 41],
    ['D', 0],
  ]);
  return scales.some((sc) => {
    if (sc.basis !== 'PERCENT' || sc.bands.length !== 7) return false;
    return sc.bands.every((b) => required.get(b.grade.toUpperCase()) === Number(b.min_value));
  });
};

const statusBadgeClass = (status: string) => {
  if (status === 'ACTIVE') {
    return 'bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/50 dark:text-emerald-300 dark:border-emerald-800/60';
  }
  if (status === 'DRAFT') {
    return 'bg-blue-50 text-[#1769FF] border-blue-200 dark:bg-blue-950/50 dark:text-[#3B82F6] dark:border-blue-800/60';
  }
  return 'bg-slate-100 text-[#475569] border-slate-200 dark:bg-[#161D29] dark:text-[#94A3B8] dark:border-[#253044]';
};

const SubjectMaxMarks: React.FC = () => {
  const { t } = useTranslation();
  const initializedFromUrl = useRef(false);

  // Start screen
  const [selectedStandard, setSelectedStandard] = useState<string>('1');
  const [selectedYear, setSelectedYear] = useState<string>('2026-27');
  const [academicYears, setAcademicYears] = useState<string[]>(FALLBACK_ACADEMIC_YEARS);
  const yearInitialized = useRef(false);
  const [schemes, setSchemes] = useState<ResultSchemeSummaryDTO[]>([]);
  const [allSchemes, setAllSchemes] = useState<ResultSchemeSummaryDTO[]>([]);
  const [loadingList, setLoadingList] = useState(false);

  // Reference data
  const [examTypes, setExamTypes] = useState<ExamType[]>([]);
  const [classes, setClasses] = useState<SchoolClassItem[]>([]);
  const [scales, setScales] = useState<GradingScaleDTO[]>([]);
  const [standardSubjects, setStandardSubjects] = useState<StandardSubjectItem[]>([]);

  // Active Wizard Scheme
  const [activeScheme, setActiveScheme] = useState<ResultSchemeDetailDTO | null>(null);
  const [step, setStep] = useState<number>(1);
  const [saving, setSaving] = useState(false);

  // Copy modal
  const [showCopyModal, setShowCopyModal] = useState(false);
  const [copySourceId, setCopySourceId] = useState<number | ''>('');

  // Step 2: Max marks (per-exam state preserved across tab switches)
  const [selectedExamTypeId, setSelectedExamTypeId] = useState<number | ''>('');
  const [coverage, setCoverage] = useState<SubjectCoverageItem[]>([]);
  const [coverageWarnings, setCoverageWarnings] = useState<string[]>([]);
  const [draftRowsByExam, setDraftRowsByExam] = useState<Record<number, DraftSubjectRow[]>>({});
  const [dirtyByExam, setDirtyByExam] = useState<Record<number, boolean>>({});
  const [newPartModal, setNewPartModal] = useState<{ open: boolean; subjectId: number | null }>({
    open: false,
    subjectId: null,
  });
  const [partForm, setPartForm] = useState({
    code: '',
    display_label: '',
    max_marks: '20',
  });
  const [copyExamTargetId, setCopyExamTargetId] = useState<number | ''>('');
  const [step1AdvancedOpen, setStep1AdvancedOpen] = useState(false);
  const [advancedOptionsOpen, setAdvancedOptionsOpen] = useState(false);
  const [extraColsByScheme, setExtraColsByScheme] = useState<Record<number, boolean>>({});
  const [selectedSubjectIds, setSelectedSubjectIds] = useState<number[]>([]);
  const [bulkScaleId, setBulkScaleId] = useState<string>('');
  const [passPercentInput, setPassPercentInput] = useState<string>('35');
  const [selectedPresetScale, setSelectedPresetScale] = useState<string>('');
  const [editingGroupId, setEditingGroupId] = useState<number | null>(null);
  const [groupForm, setGroupForm] = useState({
    code: '',
    name_en: '',
    name_mr: '',
    counts_in_total: true,
    counts_in_pass: true,
    pass_marks: '',
    member_subject_ids: [] as number[],
  });

  // Step 3: Final result
  const [finalMode, setFinalMode] = useState<'SEMESTER_2_ONLY' | 'AVERAGE_SEM_1_2' | 'OTHER'>(
    'SEMESTER_2_ONLY'
  );
  const [missingPolicy, setMissingPolicy] = useState<'USE_AVAILABLE' | 'TREAT_AS_ZERO' | 'BLOCK'>(
    'USE_AVAILABLE'
  );
  const [otherMethod, setOtherMethod] = useState<string>('WEIGHTED_PERCENT');
  const [otherRoundDecimals, setOtherRoundDecimals] = useState<number>(0);
  const [otherRoundMode, setOtherRoundMode] = useState<string>('HALF_UP');
  const [otherBestOfN, setOtherBestOfN] = useState<number>(2);
  const [otherNormalizeTo, setOtherNormalizeTo] = useState<number>(100);
  const [otherFinalExamTypeId, setOtherFinalExamTypeId] = useState<number | ''>('');
  const [otherSources, setOtherSources] = useState<{ source_exam_type_id: number; weight: number }[]>(
    []
  );

  // Step 4: Grade scale editor state
  const [scaleDraftName, setScaleDraftName] = useState('');
  const [scaleDraftBasis, setScaleDraftBasis] = useState<'PERCENT' | 'MARKS'>('PERCENT');
  const [scaleDraftBands, setScaleDraftBands] = useState<GradeBandDTO[]>([]);
  const [editingNewScale, setEditingNewScale] = useState(false);

  // Step 5: Check (Validate, Test Calculator, Preview)
  const [validation, setValidation] = useState<{
    valid: boolean;
    errors: string[];
    warnings: string[];
  } | null>(null);
  const [testExamId, setTestExamId] = useState<number | ''>('');
  const [testMarks, setTestMarks] = useState<
    Record<number, Record<number, Record<string, { marks_obtained: string; mark_status: string }>>>
  >({});
  const [testOutput, setTestOutput] = useState<any>(null);
  const [previewClassId, setPreviewClassId] = useState<number | ''>('');
  const [previewExamId, setPreviewExamId] = useState<number | ''>('');
  const [previewData, setPreviewData] = useState<any>(null);

  const isReadOnly = activeScheme !== null && activeScheme.status !== 'DRAFT';

  const loadReferenceData = async () => {
    try {
      const [exRes, clsRes, scRes, allSchRes, ayRes] = await Promise.all([
        resultApi.getExamTypes(),
        api.get('/admin/classes/'),
        gradingScalesApi.list(),
        resultSchemesApi.list(),
        resultSchemesApi.academicYears().catch(() => null),
      ]);
      setExamTypes(exRes || []);
      setClasses(clsRes.data || []);
      setScales(scRes || []);
      setAllSchemes(allSchRes || []);
      if (ayRes) {
        if (ayRes.years?.length) setAcademicYears(ayRes.years);
        if (!yearInitialized.current && ayRes.current_year) {
          yearInitialized.current = true;
          setSelectedYear(ayRes.current_year);
        }
      }
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to load reference data'));
    }
  };

  const loadSchemesForSelection = async () => {
    setLoadingList(true);
    try {
      const list = await resultSchemesApi.list({
        class_name: selectedStandard,
        academic_year: selectedYear,
      });
      setSchemes(list);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Failed to load rulebook versions'));
    } finally {
      setLoadingList(false);
    }
  };

  const activeExamIdNum = Number(selectedExamTypeId) || 0;
  const activeSchemeExam = useMemo(
    () => activeScheme?.exams.find((e) => e.exam_type_id === activeExamIdNum) || null,
    [activeScheme, activeExamIdNum]
  );
  const activeExamShowPassFail = activeSchemeExam ? activeSchemeExam.show_pass_fail !== false : true;
  const draftRows = useMemo(
    () => (activeExamIdNum ? draftRowsByExam[activeExamIdNum] || [] : []),
    [draftRowsByExam, activeExamIdNum]
  );
  const currentExamDirty = Boolean(activeExamIdNum && dirtyByExam[activeExamIdNum]);
  const isStep2Dirty = useMemo(() => Object.values(dirtyByExam).some(Boolean), [dirtyByExam]);

  const updateUrlParams = (schemeId: number | null, stepNum: number, examId: number | '') => {
    const url = new URL(window.location.href);
    if (schemeId === null) {
      url.searchParams.delete('schemeId');
      url.searchParams.delete('step');
      url.searchParams.delete('examTypeId');
    } else {
      url.searchParams.set('schemeId', String(schemeId));
      url.searchParams.set('step', String(stepNum));
      if (examId !== '') {
        url.searchParams.set('examTypeId', String(examId));
      } else {
        url.searchParams.delete('examTypeId');
      }
    }
    window.history.replaceState(null, '', `${url.pathname}${url.search}${url.hash}`);
  };

  useEffect(() => {
    loadReferenceData();
  }, []);

  useEffect(() => {
    loadSchemesForSelection();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedStandard, selectedYear]);

  useEffect(() => {
    if (initializedFromUrl.current) return;
    initializedFromUrl.current = true;
    const params = new URLSearchParams(window.location.search);
    const rawSchemeId = params.get('schemeId');
    if (!rawSchemeId || Number.isNaN(Number(rawSchemeId))) return;
    const rawStep = Number(params.get('step') || '1');
    const initialStep = rawStep >= 1 && rawStep <= 5 ? rawStep : 1;
    const rawExamId = params.get('examTypeId');
    const initialExamId =
      rawExamId && !Number.isNaN(Number(rawExamId)) ? Number(rawExamId) : undefined;
    openScheme(Number(rawSchemeId), initialStep, initialExamId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!activeScheme || examTypes.length === 0) return;
    syncFinalResultStateFromScheme(activeScheme, examTypes);
  }, [activeScheme, examTypes]);

  useEffect(() => {
    if (!isStep2Dirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [isStep2Dirty]);

  const syncFinalResultStateFromScheme = (detail: ResultSchemeDetailDTO, allEx: ExamType[]) => {
    const etMap = new Map(allEx.map((e) => [e.id, e]));
    const finalExam = detail.exams.find((e) => e.is_final);
    setMissingPolicy(detail.missing_source_policy || 'USE_AVAILABLE');

    if (finalExam) {
      const et = etMap.get(finalExam.exam_type_id);
      if (finalExam.kind === 'DIRECT' && et && isSem2Name(et.name)) {
        setFinalMode('SEMESTER_2_ONLY');
        return;
      }
      if (
        finalExam.kind === 'DERIVED' &&
        et &&
        isAnnualName(et.name) &&
        finalExam.method === 'AVERAGE_MARKS'
      ) {
        setFinalMode('AVERAGE_SEM_1_2');
        return;
      }
      setFinalMode('OTHER');
      setOtherMethod(finalExam.method || 'WEIGHTED_PERCENT');
      setOtherRoundDecimals(finalExam.subject_round_decimals ?? 0);
      setOtherRoundMode(finalExam.subject_round_mode || 'HALF_UP');
      setOtherBestOfN(finalExam.best_of_n ?? 2);
      setOtherNormalizeTo(Number(finalExam.normalize_to ?? 100));
      setOtherFinalExamTypeId(finalExam.exam_type_id);
      setOtherSources(
        (finalExam.sources || []).map((s) => ({
          source_exam_type_id: s.source_exam_type_id,
          weight: Number(s.weight ?? 50),
        }))
      );
      return;
    }

    const stdNum = Number(detail.class_name);
    if (!Number.isNaN(stdNum) && stdNum >= 9) {
      setFinalMode('AVERAGE_SEM_1_2');
    } else {
      setFinalMode('SEMESTER_2_ONLY');
    }
  };

  const buildDraftRows = (
    detail: ResultSchemeDetailDTO,
    stdSubjs: StandardSubjectItem[],
    covItems: SubjectCoverageItem[],
    examTypeId: number | ''
  ): DraftSubjectRow[] => {
    const stdById = new Map(stdSubjs.map((s) => [s.subject_id, s]));
    const covById = new Map(covItems.map((c) => [c.subject_id, c]));
    const activeExam = detail.exams.find((e) => e.exam_type_id === Number(examTypeId));

    const seenIds = new Set<number>();
    const combined: {
      subject_id: number;
      subject_name: string;
      code: string;
      divisions: string[];
      unassignedWarning: boolean;
      ss?: SchemeSubjectDTO;
    }[] = [];

    for (const st of stdSubjs) {
      seenIds.add(st.subject_id);
      const ss = detail.subjects.find((s) => s.subject_id === st.subject_id);
      combined.push({
        subject_id: st.subject_id,
        subject_name: st.subject_name,
        code: st.code,
        divisions: st.divisions,
        unassignedWarning: false,
        ss,
      });
    }

    for (const ss of detail.subjects) {
      if (seenIds.has(ss.subject_id)) continue;
      const cov = covById.get(ss.subject_id);
      combined.push({
        subject_id: ss.subject_id,
        subject_name: cov?.subject_name || `Subject ${ss.subject_id}`,
        code: '',
        divisions: cov?.divisions || [],
        unassignedWarning: true,
        ss,
      });
    }

    const distinctOrders = new Set(
      combined.map((item) => item.ss?.display_order ?? 0)
    );
    const hasCustomOrder =
      distinctOrders.size > 1 &&
      combined.some((item) => (item.ss?.display_order ?? 0) > 0);

    combined.sort((a, b) => {
      const aGradeOnly = a.ss?.kind === 'GRADE_ONLY' ? 1 : 0;
      const bGradeOnly = b.ss?.kind === 'GRADE_ONLY' ? 1 : 0;
      if (aGradeOnly !== bGradeOnly) return aGradeOnly - bGradeOnly;
      if (hasCustomOrder) {
        const oa = a.ss && a.ss.display_order > 0 ? a.ss.display_order : 999999;
        const ob = b.ss && b.ss.display_order > 0 ? b.ss.display_order : 999999;
        if (oa !== ob) return oa - ob;
      }
      if (a.unassignedWarning !== b.unassignedWarning) return a.unassignedWarning ? 1 : -1;
      const ka = subjectSortKey(a.code, a.subject_name, a.subject_id, a.ss?.kind);
      const kb = subjectSortKey(b.code, b.subject_name, b.subject_id, b.ss?.kind);
      if (ka[0] !== kb[0]) return ka[0] - kb[0];
      return ka[1] - kb[1];
    });

    // Keep group members contiguous at the position of their first member
    const groupedCombined: typeof combined = [];
    const emittedSubjIds = new Set<number>();
    for (const item of combined) {
      if (emittedSubjIds.has(item.subject_id)) continue;
      const gid = item.ss?.group_id;
      if (gid) {
        const members = combined.filter((c) => c.ss?.group_id === gid);
        for (const m of members) {
          groupedCombined.push(m);
          emittedSubjIds.add(m.subject_id);
        }
      } else {
        groupedCombined.push(item);
        emittedSubjIds.add(item.subject_id);
      }
    }

    const examObj = examTypes.find((et) => et.id === Number(examTypeId)) || null;
    const examHasAnySavedParts = Boolean(activeExam && activeExam.components.length > 0);
    const isUnit = examObj ? isUnitExam(examObj) : false;

    return groupedCombined.map((item, idx) => {
      const existingComps = activeExam
        ? activeExam.components
            .filter((c) => c.subject_id === item.subject_id)
            .sort((a, b) => a.display_order - b.display_order)
        : [];

      let parts: DraftPart[];
      let template: PartTemplateKey;
      if (existingComps.length > 0) {
        parts = existingComps.map((c, cIdx) => ({
          code: c.code,
          display_label: c.display_label,
          max_marks: String(c.max_marks),
          display_order: c.display_order || cIdx + 1,
        }));
        template = detectTemplate(
          existingComps,
          item.code,
          detail.class_name,
          examObj,
          examHasAnySavedParts
        );
      } else {
        const defTpl = examHasAnySavedParts
          ? 'NONE'
          : defaultTemplateForCode(item.code, detail.class_name, examObj);
        template = defTpl;
        parts =
          defTpl === 'NONE'
            ? []
            : PART_TEMPLATES[defTpl].map((p) => ({
                ...p,
                max_marks:
                  defTpl === 'SINGLE' && !isUnit && isMiddleStd(detail.class_name) ? '100' : '',
              }));
      }

      return {
        subject_id: item.subject_id,
        subject_name: item.subject_name,
        code: item.code,
        divisions: item.divisions,
        unassignedWarning: item.unassignedWarning || !stdById.has(item.subject_id),
        template,
        parts,
        counts_in_total: item.ss ? item.ss.counts_in_total : true,
        counts_in_pass:
          item.ss && item.ss.counts_in_pass !== undefined
            ? Boolean(item.ss.counts_in_pass)
            : defaultCountsInPassForCode(item.code, detail.class_name),
        show_grade:
          item.ss && item.ss.kind === 'GRADE_ONLY'
            ? true
            : item.ss && item.ss.show_grade !== undefined
            ? Boolean(item.ss.show_grade)
            : !(detail.class_name === '9' || detail.class_name === '10'),
        slot_code: item.ss && item.ss.slot_code ? item.ss.slot_code : '',
        pass_marks:
          item.ss && item.ss.pass_marks !== null && item.ss.pass_marks !== undefined
            ? String(item.ss.pass_marks)
            : '',
        kind: item.ss ? item.ss.kind : 'SCORED',
        grade_scale_id: item.ss?.grade_scale_id ?? null,
        group_id: item.ss?.group_id ?? null,
        display_order: item.ss ? item.ss.display_order : idx + 1,
      };
    });
  };

  const buildAllExamDraftRows = (
    detail: ResultSchemeDetailDTO,
    stdSubjs: StandardSubjectItem[],
    covItems: SubjectCoverageItem[]
  ): Record<number, DraftSubjectRow[]> => {
    const out: Record<number, DraftSubjectRow[]> = {};
    for (const ex of detail.exams) {
      if (ex.kind !== 'DIRECT') continue;
      out[ex.exam_type_id] = buildDraftRows(detail, stdSubjs, covItems, ex.exam_type_id);
    }
    return out;
  };

  const refreshStep2Data = async (
    scheme: ResultSchemeDetailDTO,
    examTypeId?: number | '',
    forceReloadAll = true
  ) => {
    const latest =
      scheme.status === 'DRAFT'
        ? await resultSchemesApi.syncSubjects(scheme.id)
        : await resultSchemesApi.get(scheme.id);
    setActiveScheme(latest);

    const [stdSubjs, cov] = await Promise.all([
      resultSchemesApi.standardSubjects(latest.class_name),
      resultSchemesApi.subjectCoverage(latest.id),
    ]);
    setStandardSubjects(stdSubjs);
    setCoverage(cov.subjects);
    setCoverageWarnings(cov.warnings);

    const firstDirect = latest.exams.find((e) => e.kind === 'DIRECT');
    const hasCurrent =
      examTypeId !== undefined &&
      examTypeId !== '' &&
      latest.exams.some((e) => e.kind === 'DIRECT' && e.exam_type_id === Number(examTypeId));
    const targetExId = hasCurrent ? Number(examTypeId) : firstDirect ? firstDirect.exam_type_id : '';
    setSelectedExamTypeId(targetExId);
    updateUrlParams(latest.id, 2, targetExId);

    if (forceReloadAll) {
      setDraftRowsByExam(buildAllExamDraftRows(latest, stdSubjs, cov.subjects));
      setDirtyByExam({});
    }
    return latest;
  };

  const openScheme = async (id: number, initialStep = 1, initialExamId?: number) => {
    try {
      let detail = await resultSchemesApi.get(id);
      if (initialStep === 2 && detail.status === 'DRAFT') {
        detail = await resultSchemesApi.syncSubjects(id);
      }
      setActiveScheme(detail);
      setStep(initialStep);
      setValidation(null);
      setTestOutput(null);
      setPreviewData(null);

      const directList = detail.exams.filter((e) => e.kind === 'DIRECT');
      const matchedInitialExam =
        initialExamId !== undefined &&
        directList.some((e) => e.exam_type_id === initialExamId)
          ? initialExamId
          : directList[0]?.exam_type_id ?? '';
      setSelectedExamTypeId(matchedInitialExam);
      setTestExamId(
        detail.exams.find((e) => e.is_final)?.exam_type_id ?? detail.exams[0]?.exam_type_id ?? ''
      );
      setPreviewExamId(
        detail.exams.find((e) => e.is_final)?.exam_type_id ?? detail.exams[0]?.exam_type_id ?? ''
      );

      if (detail.overall_scale) {
        setScaleDraftName(detail.overall_scale.name);
        setScaleDraftBasis(detail.overall_scale.basis);
        setScaleDraftBands(detail.overall_scale.bands);
        setEditingNewScale(false);
      }
      setPassPercentInput(String(detail.pass_percent ?? 35));
      setStep1AdvancedOpen(detail.exams.some((e) => e.grade_scale_id != null));
      const defaultExtraCols =
        detail.class_name === '9' ||
        detail.class_name === '10' ||
        (detail.groups?.length ?? 0) > 0 ||
        detail.subjects.some(
          (s) =>
            s.kind === 'GRADE_ONLY' ||
            s.grade_scale_id != null ||
            s.counts_in_pass === false ||
            (s.pass_marks !== null && s.pass_marks !== undefined) ||
            Boolean(s.slot_code && s.slot_code.trim())
        );
      setAdvancedOptionsOpen(
        extraColsByScheme[detail.id] !== undefined
          ? extraColsByScheme[detail.id]
          : defaultExtraCols
      );

      syncFinalResultStateFromScheme(detail, examTypes);

      const [stdSubjs, cov] = await Promise.all([
        resultSchemesApi.standardSubjects(detail.class_name),
        resultSchemesApi.subjectCoverage(id),
      ]);
      setStandardSubjects(stdSubjs);
      setCoverage(cov.subjects);
      setCoverageWarnings(cov.warnings);
      setDraftRowsByExam(buildAllExamDraftRows(detail, stdSubjs, cov.subjects));
      setDirtyByExam({});
      updateUrlParams(detail.id, initialStep, matchedInitialExam);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to open rulebook'));
    }
  };

  const handleBackToList = () => {
    if (step === 2 && isStep2Dirty) {
      if (!window.confirm(t('rulebook.confirm_leave_unsaved'))) return;
    }
    setActiveScheme(null);
    setDraftRowsByExam({});
    setDirtyByExam({});
    updateUrlParams(null, 1, '');
  };

  const handleStepChange = async (nextStep: number) => {
    if (!activeScheme) return;
    if (step === 2 && nextStep !== 2 && isStep2Dirty) {
      if (!window.confirm(t('rulebook.confirm_leave_unsaved'))) return;
    }
    setStep(nextStep);
    updateUrlParams(activeScheme.id, nextStep, selectedExamTypeId);
    if (nextStep === 2) {
      try {
        await refreshStep2Data(activeScheme, selectedExamTypeId, !isStep2Dirty);
      } catch (err: any) {
        toast.error(getApiErrorMessage(err, 'Failed to load Step 2 subjects'));
      }
    }
  };

  const handleCreateNewScheme = async () => {
    setSaving(true);
    try {
      const created = await resultSchemesApi.create({
        class_name: selectedStandard,
        academic_year: selectedYear,
        overall_scale_id: scales[0]?.id ?? null,
      });
      await loadSchemesForSelection();
      await loadReferenceData();
      await openScheme(created.id);
      toast.success('Created new draft rulebook');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to create rulebook'));
    } finally {
      setSaving(false);
    }
  };

  const handlePrepareNextAcademicYear = async () => {
    const startYr = Number(selectedYear.split('-')[0]);
    if (Number.isNaN(startYr)) return;
    const nextYear = `${startYr + 1}-${String((startYr + 2) % 100).padStart(2, '0')}`;
    if (
      !window.confirm(
        `Create DRAFT rulebooks in ${nextYear} from all valid ACTIVE rulebooks in ${selectedYear}?`
      )
    ) {
      return;
    }
    setSaving(true);
    try {
      const res = await resultSchemesApi.rollover(selectedYear, nextYear);
      await loadReferenceData();
      setSelectedYear(nextYear);
      await loadSchemesForSelection();
      toast.success(
        `Rollover to ${nextYear}: ${res.created.length} created, ${res.skipped.length} skipped`
      );
      if (res.skipped.length > 0) {
        const details = res.skipped
          .slice(0, 3)
          .map((s) => `Std ${s.class_name}: ${s.reason}`)
          .join(' | ');
        toast(details, { duration: 6000 });
      }
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to prepare next academic year'));
    } finally {
      setSaving(false);
    }
  };

  const handleQuickSetup = async () => {
    setSaving(true);
    try {
      const created = await resultSchemesApi.quickSetup({
        class_name: selectedStandard,
        academic_year: selectedYear,
      });
      await loadSchemesForSelection();
      await loadReferenceData();
      await openScheme(created.id, 5);
      toast.success(`Quick setup created draft rulebook for Std ${selectedStandard}`);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Quick setup failed'));
    } finally {
      setSaving(false);
    }
  };

  const handleCopyScheme = async () => {
    if (!copySourceId) return;
    setSaving(true);
    try {
      const copied = await resultSchemesApi.copy(Number(copySourceId), {
        target_class_name: selectedStandard,
        target_academic_year: selectedYear,
      });
      setShowCopyModal(false);
      await loadSchemesForSelection();
      await loadReferenceData();
      await openScheme(copied.id);
      toast.success('Copied rulebook to new draft');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to copy rulebook'));
    } finally {
      setSaving(false);
    }
  };

  const handleCreateNewVersionFromActive = async () => {
    if (!activeScheme) return;
    setSaving(true);
    try {
      const copied = await resultSchemesApi.copy(activeScheme.id);
      await loadSchemesForSelection();
      await openScheme(copied.id);
      toast.success('Created new draft version');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to create new version'));
    } finally {
      setSaving(false);
    }
  };

  // Step 1: Toggle Exam (preserve is_final, show_pass_fail & existing config)
  const buildExamsReplacePayload = (
    exams: {
      exam_type_id: number;
      kind: 'DIRECT' | 'DERIVED';
      display_order?: number;
      method?: string | null;
      normalize_to?: number | null;
      best_of_n?: number | null;
      subject_round_decimals?: number | null;
      subject_round_mode?: string | null;
      is_final?: boolean;
      show_pass_fail?: boolean;
      grade_scale_id?: number | null;
      sources?: { source_exam_type_id: number; weight?: number | null }[];
    }[]
  ) =>
    exams.map((e, idx) => ({
      exam_type_id: e.exam_type_id,
      kind: e.kind,
      display_order: idx + 1,
      method: e.method ?? null,
      normalize_to: e.normalize_to ?? null,
      best_of_n: e.best_of_n ?? null,
      subject_round_decimals: e.subject_round_decimals ?? null,
      subject_round_mode: e.subject_round_mode ?? null,
      is_final: Boolean(e.is_final),
      show_pass_fail: e.show_pass_fail ?? true,
      grade_scale_id: e.grade_scale_id ?? null,
      sources: e.sources || [],
    }));

  const handleToggleExam = async (examType: ExamType, enabled: boolean) => {
    if (!activeScheme || isReadOnly) return;
    const current = activeScheme.exams.filter((e) => e.exam_type_id !== examType.id);
    const nextExams = enabled
      ? [
          ...current,
          {
            exam_type_id: examType.id,
            kind: 'DIRECT' as const,
            display_order: current.length + 1,
            method: null,
            normalize_to: null,
            best_of_n: null,
            subject_round_decimals: null,
            subject_round_mode: null,
            is_final: false,
            show_pass_fail: !isUnitExam(examType),
            sources: [],
          },
        ]
      : current;

    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        buildExamsReplacePayload(nextExams)
      );
      setActiveScheme(updated);
      const firstDirect = updated.exams.find((e) => e.kind === 'DIRECT');
      if (firstDirect && (!selectedExamTypeId || !updated.exams.some((e) => e.exam_type_id === Number(selectedExamTypeId)))) {
        setSelectedExamTypeId(firstDirect.exam_type_id);
      } else if (!firstDirect) {
        setSelectedExamTypeId('');
      }
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to update exams'));
    } finally {
      setSaving(false);
    }
  };

  const handleToggleExamShowPassFail = async (examTypeId: number, showPassFail: boolean) => {
    if (!activeScheme || isReadOnly) return;
    const nextExams = activeScheme.exams.map((e) =>
      e.exam_type_id === examTypeId ? { ...e, show_pass_fail: showPassFail } : e
    );
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        buildExamsReplacePayload(nextExams)
      );
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to update exam pass/fail setting'));
    } finally {
      setSaving(false);
    }
  };

  const handleChangeExamGradeScale = async (examTypeId: number, gradeScaleId: number | null) => {
    if (!activeScheme || isReadOnly) return;
    const nextExams = activeScheme.exams.map((e) =>
      e.exam_type_id === examTypeId ? { ...e, grade_scale_id: gradeScaleId } : e
    );
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        buildExamsReplacePayload(nextExams)
      );
      setActiveScheme(updated);
      toast.success('Updated exam grade scale');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to update exam grade scale'));
    } finally {
      setSaving(false);
    }
  };

  const [customSlotSubjects, setCustomSlotSubjects] = useState<Record<number, boolean>>({});

  const slotMismatchSet = useMemo(() => {
    const totalsBySlot = new Map<string, Set<number>>();
    for (const row of draftRows) {
      if (!row.counts_in_total || row.template === 'NONE') continue;
      const slot = row.slot_code.trim().toUpperCase();
      if (!slot) continue;
      const rowTotal = row.parts.reduce((acc, p) => {
        const n = Number(p.max_marks);
        return acc + (!Number.isNaN(n) && n > 0 ? n : 0);
      }, 0);
      if (!totalsBySlot.has(slot)) totalsBySlot.set(slot, new Set());
      totalsBySlot.get(slot)!.add(rowTotal);
    }
    const mismatched = new Set<string>();
    totalsBySlot.forEach((set, slot) => {
      if (set.size > 1) mismatched.add(slot);
    });
    return mismatched;
  }, [draftRows]);

  const getRowValidationErrors = (row: DraftSubjectRow): string[] => {
    const errs: string[] = [];
    if (row.template === 'NONE') {
      return errs;
    }
    if (row.parts.length === 0) {
      errs.push(t('rulebook.val_no_parts'));
      return errs;
    }
    const hasBadPart = row.parts.some((p) => {
      const n = Number(p.max_marks);
      return p.max_marks.trim() === '' || Number.isNaN(n) || n <= 0;
    });
    if (hasBadPart) {
      errs.push(t('rulebook.val_max_marks_gt_zero'));
    }
    const rowTotal = row.parts.reduce((acc, p) => {
      const n = Number(p.max_marks);
      return acc + (!Number.isNaN(n) && n > 0 ? n : 0);
    }, 0);
    if (activeExamShowPassFail && row.pass_marks.trim() !== '') {
      const pm = Number(row.pass_marks);
      if (Number.isNaN(pm) || pm < 0 || (rowTotal > 0 && pm > rowTotal)) {
        errs.push(t('rulebook.val_pass_above_total'));
      }
    }
    const slotKey = row.slot_code.trim().toUpperCase();
    if (row.counts_in_total && slotKey && slotMismatchSet.has(slotKey)) {
      errs.push(t('rulebook.val_slot_total_mismatch'));
    }
    return errs;
  };

  const activeGroupById = useMemo(
    () => new Map((activeScheme?.groups || []).map((g) => [g.id, g])),
    [activeScheme?.groups]
  );

  const groupRowTotals = useMemo(() => {
    const totals = new Map<number, number>();
    for (const row of draftRows) {
      if (!row.group_id || !activeGroupById.has(row.group_id) || row.template === 'NONE') continue;
      const rowTotal = row.parts.reduce((acc, p) => {
        const n = Number(p.max_marks);
        return acc + (!Number.isNaN(n) && n > 0 ? n : 0);
      }, 0);
      totals.set(row.group_id, (totals.get(row.group_id) ?? 0) + rowTotal);
    }
    return totals;
  }, [draftRows, activeGroupById]);

  const grandTotalMax = useMemo(() => {
    let total = 0;
    const slotMax = new Map<string, number>();
    groupRowTotals.forEach((grpTotal, gid) => {
      const grp = activeGroupById.get(gid);
      if (grp?.counts_in_total) {
        total += grpTotal;
      }
    });
    for (const row of draftRows) {
      if (row.group_id && activeGroupById.has(row.group_id)) continue;
      if (row.kind === 'GRADE_ONLY' || !row.counts_in_total || row.template === 'NONE') continue;
      const rowTotal = row.parts.reduce((acc, p) => {
        const n = Number(p.max_marks);
        return acc + (!Number.isNaN(n) && n > 0 ? n : 0);
      }, 0);
      const slotKey = row.slot_code.trim().toUpperCase();
      if (!slotKey) {
        total += rowTotal;
      } else {
        slotMax.set(slotKey, Math.max(slotMax.get(slotKey) ?? 0, rowTotal));
      }
    }
    slotMax.forEach((v) => {
      total += v;
    });
    return total;
  }, [draftRows, activeGroupById, groupRowTotals]);

  const handleSelectStep2ExamTab = (examTypeId: number) => {
    if (!activeScheme) return;
    setSelectedExamTypeId(examTypeId);
    updateUrlParams(activeScheme.id, 2, examTypeId);
    if (!draftRowsByExam[examTypeId]) {
      setDraftRowsByExam((prev) => ({
        ...prev,
        [examTypeId]: buildDraftRows(activeScheme, standardSubjects, coverage, examTypeId),
      }));
    }
  };

  const updateCurrentExamRows = (
    updater: (rows: DraftSubjectRow[]) => DraftSubjectRow[],
    markDirty = true
  ) => {
    if (!activeExamIdNum) return;
    setDraftRowsByExam((prev) => ({
      ...prev,
      [activeExamIdNum]: updater(prev[activeExamIdNum] || []),
    }));
    if (markDirty) {
      setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: true }));
    }
  };

  const updateSubjectRuleAcrossExams = (
    subjectId: number,
    patch: {
      counts_in_total?: boolean;
      counts_in_pass?: boolean;
      show_grade?: boolean;
      slot_code?: string;
      pass_marks?: string;
      kind?: 'SCORED' | 'GRADE_ONLY';
      grade_scale_id?: number | null;
      group_id?: number | null;
    }
  ) => {
    if (!activeExamIdNum) return;
    setDraftRowsByExam((prev) => {
      const next: Record<number, DraftSubjectRow[]> = {};
      for (const [exIdStr, rows] of Object.entries(prev)) {
        next[Number(exIdStr)] = rows.map((r) =>
          r.subject_id === subjectId ? { ...r, ...patch } : r
        );
      }
      return next;
    });
    setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: true }));
  };

  const handleMoveSubjectRow = async (subjectId: number, direction: 'up' | 'down') => {
    if (!activeScheme || isReadOnly || !activeExamIdNum) return;
    const currentRows = draftRowsByExam[activeExamIdNum] || [];
    const idx = currentRows.findIndex((r) => r.subject_id === subjectId);
    if (idx < 0) return;
    const swapIdx = direction === 'up' ? idx - 1 : idx + 1;
    if (swapIdx < 0 || swapIdx >= currentRows.length) return;

    const reorderedCurrent = [...currentRows];
    const [moved] = reorderedCurrent.splice(idx, 1);
    reorderedCurrent.splice(swapIdx, 0, moved);
    const orderedIds = reorderedCurrent.map((r) => r.subject_id);
    const rankById = new Map(orderedIds.map((id, i) => [id, i + 1]));

    setDraftRowsByExam((prev) => {
      const next: Record<number, DraftSubjectRow[]> = {};
      for (const [exIdStr, rows] of Object.entries(prev)) {
        next[Number(exIdStr)] = [...rows]
          .sort(
            (a, b) =>
              (rankById.get(a.subject_id) ?? 999999) -
              (rankById.get(b.subject_id) ?? 999999)
          )
          .map((r, i) => ({ ...r, display_order: i + 1 }));
      }
      return next;
    });

    setSaving(true);
    try {
      const subjPayload = reorderedCurrent.map((row, i) => ({
        subject_id: row.subject_id,
        kind: row.kind,
        slot_code: row.slot_code.trim().toUpperCase() || null,
        counts_in_total: row.kind === 'GRADE_ONLY' ? false : row.counts_in_total,
        pass_marks: row.pass_marks.trim() === '' ? null : Number(row.pass_marks),
        counts_in_pass: row.kind === 'GRADE_ONLY' ? false : row.counts_in_pass,
        show_grade: row.kind === 'GRADE_ONLY' ? true : row.show_grade,
        grade_scale_id: row.grade_scale_id,
        group_id: row.group_id,
        display_order: i + 1,
      }));
      const updated = await resultSchemesApi.replaceSubjects(activeScheme.id, subjPayload);
      setActiveScheme(updated);
      toast.success('Subject order saved');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to save subject order'));
    } finally {
      setSaving(false);
    }
  };

  const handleResetStandardOrder = async () => {
    if (!activeScheme || isReadOnly || !activeExamIdNum) return;
    const currentRows = draftRowsByExam[activeExamIdNum] || [];
    const baseSorted = [...currentRows].sort((a, b) => {
      const ka = subjectSortKey(a.code, a.subject_name, a.subject_id, a.kind);
      const kb = subjectSortKey(b.code, b.subject_name, b.subject_id, b.kind);
      return ka[0] !== kb[0] ? ka[0] - kb[0] : ka[1] - kb[1];
    });
    const sortedRows: DraftSubjectRow[] = [];
    const seen = new Set<number>();
    for (const r of baseSorted) {
      if (seen.has(r.subject_id)) continue;
      if (r.group_id) {
        for (const m of baseSorted.filter((x) => x.group_id === r.group_id)) {
          sortedRows.push(m);
          seen.add(m.subject_id);
        }
      } else {
        sortedRows.push(r);
        seen.add(r.subject_id);
      }
    }
    const rankById = new Map(sortedRows.map((r, i) => [r.subject_id, i + 1]));

    setDraftRowsByExam((prev) => {
      const next: Record<number, DraftSubjectRow[]> = {};
      for (const [exIdStr, rows] of Object.entries(prev)) {
        next[Number(exIdStr)] = [...rows]
          .sort(
            (a, b) =>
              (rankById.get(a.subject_id) ?? 999999) -
              (rankById.get(b.subject_id) ?? 999999)
          )
          .map((r, i) => ({ ...r, display_order: i + 1 }));
      }
      return next;
    });

    setSaving(true);
    try {
      const subjPayload = sortedRows.map((row, i) => ({
        subject_id: row.subject_id,
        kind: row.kind,
        slot_code: row.slot_code.trim().toUpperCase() || null,
        counts_in_total: row.kind === 'GRADE_ONLY' ? false : row.counts_in_total,
        pass_marks: row.pass_marks.trim() === '' ? null : Number(row.pass_marks),
        counts_in_pass: row.kind === 'GRADE_ONLY' ? false : row.counts_in_pass,
        show_grade: row.kind === 'GRADE_ONLY' ? true : row.show_grade,
        grade_scale_id: row.grade_scale_id,
        group_id: row.group_id,
        display_order: i + 1,
      }));
      const updated = await resultSchemesApi.replaceSubjects(activeScheme.id, subjPayload);
      setActiveScheme(updated);
      toast.success('Subject order reset to standard order');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to reset subject order'));
    } finally {
      setSaving(false);
    }
  };

  const handleChangeRowTemplate = (subjectId: number, tpl: PartTemplateKey) => {
    if (tpl === 'CUSTOM') return;
    if (tpl === 'NONE') {
      updateCurrentExamRows((rows) =>
        rows.map((row) =>
          row.subject_id === subjectId ? { ...row, template: 'NONE', parts: [] } : row
        )
      );
      return;
    }
    const activeExamObj = examTypes.find((et) => et.id === activeExamIdNum) || null;
    const isUnit = activeExamObj ? isUnitExam(activeExamObj) : false;
    updateCurrentExamRows((rows) =>
      rows.map((row) => {
        if (row.subject_id !== subjectId) return row;
        const existingByCode = new Map(row.parts.map((p) => [p.code.toUpperCase(), p.max_marks]));
        const nextParts: DraftPart[] = PART_TEMPLATES[tpl].map((p) => ({
          ...p,
          max_marks:
            existingByCode.get(p.code) ??
            (tpl === 'SINGLE' && !isUnit && isMiddleStd(activeScheme?.class_name) ? '100' : ''),
        }));
        return { ...row, template: tpl, parts: nextParts };
      })
    );
  };

  const handlePartMaxChange = (subjectId: number, code: string, val: string) => {
    updateCurrentExamRows((rows) =>
      rows.map((row) => {
        if (row.subject_id !== subjectId) return row;
        return {
          ...row,
          parts: row.parts.map((p) => (p.code === code ? { ...p, max_marks: val } : p)),
        };
      })
    );
  };

  const handleRemoveDraftPart = (subjectId: number, code: string) => {
    updateCurrentExamRows((rows) =>
      rows.map((row) => {
        if (row.subject_id !== subjectId) return row;
        const nextParts = row.parts.filter((p) => p.code !== code);
        const activeExamObj = examTypes.find((et) => et.id === activeExamIdNum) || null;
        return {
          ...row,
          parts: nextParts,
          template: detectTemplate(nextParts, row.code, activeScheme?.class_name, activeExamObj, true),
        };
      })
    );
  };

  const handleAddCustomPartSubmit = () => {
    if (newPartModal.subjectId === null) return;
    const maxNum = Number(partForm.max_marks);
    if (!partForm.code.trim() || !partForm.display_label.trim() || Number.isNaN(maxNum) || maxNum <= 0) {
      toast.error(t('rulebook.val_max_marks_gt_zero'));
      return;
    }
    const cleanCode = partForm.code.trim().toUpperCase();
    const activeExamObj = examTypes.find((et) => et.id === activeExamIdNum) || null;
    updateCurrentExamRows((rows) =>
      rows.map((row) => {
        if (row.subject_id !== newPartModal.subjectId) return row;
        if (row.parts.some((p) => p.code.toUpperCase() === cleanCode)) {
          toast.error(`Part code ${cleanCode} already exists in this row`);
          return row;
        }
        const nextParts: DraftPart[] = [
          ...row.parts,
          {
            code: cleanCode,
            display_label: partForm.display_label.trim(),
            max_marks: String(maxNum),
            display_order: row.parts.length + 1,
          },
        ];
        return {
          ...row,
          parts: nextParts,
          template: detectTemplate(nextParts, row.code, activeScheme?.class_name, activeExamObj, true),
        };
      })
    );
    setNewPartModal({ open: false, subjectId: null });
    setPartForm({ code: '', display_label: '', max_marks: '20' });
  };

  const saveStep2ToBackend = async (): Promise<ResultSchemeDetailDTO | null> => {
    if (!activeScheme || isReadOnly || !activeExamIdNum) return null;

    const currentRows = draftRowsByExam[activeExamIdNum] || [];
    for (const row of currentRows) {
      const errs = getRowValidationErrors(row);
      if (errs.length > 0) {
        toast.error(`${row.subject_name}: ${errs[0]}`);
        return null;
      }
    }

    setSaving(true);
    try {
      const subjPayload = currentRows.map((row, idx) => ({
        subject_id: row.subject_id,
        kind: row.kind,
        slot_code: row.slot_code.trim().toUpperCase() || null,
        counts_in_total: row.kind === 'GRADE_ONLY' ? false : row.counts_in_total,
        pass_marks: row.pass_marks.trim() === '' ? null : Number(row.pass_marks),
        counts_in_pass: row.kind === 'GRADE_ONLY' ? false : row.counts_in_pass,
        show_grade: row.kind === 'GRADE_ONLY' ? true : row.show_grade,
        grade_scale_id: row.grade_scale_id,
        group_id: row.group_id,
        display_order: idx + 1,
      }));
      await resultSchemesApi.replaceSubjects(activeScheme.id, subjPayload);

      const examComponents: (Omit<SchemeComponentDTO, 'id' | 'scheme_exam_id'> & {
        exam_type_id: number;
      })[] = [];
      for (const row of currentRows) {
        row.parts.forEach((p, idx) => {
          examComponents.push({
            exam_type_id: activeExamIdNum,
            subject_id: row.subject_id,
            code: p.code.trim().toUpperCase(),
            display_label: p.display_label.trim(),
            max_marks: Number(p.max_marks),
            include_in_total: true,
            include_in_pass: true,
            is_required: true,
            display_order: idx + 1,
          });
        });
      }

      await resultSchemesApi.replaceComponents(activeScheme.id, examComponents, activeExamIdNum);
      const fresh = await resultSchemesApi.get(activeScheme.id);
      setActiveScheme(fresh);

      setDraftRowsByExam((prev) => {
        const next: Record<number, DraftSubjectRow[]> = {};
        const subjMeta = new Map(
          fresh.subjects.map((s) => [
            s.subject_id,
            {
              kind: s.kind,
              grade_scale_id: s.grade_scale_id ?? null,
              group_id: s.group_id ?? null,
              counts_in_total: s.counts_in_total,
              counts_in_pass: s.counts_in_pass ?? true,
              show_grade: s.kind === 'GRADE_ONLY' ? true : (s.show_grade ?? true),
              slot_code: s.slot_code || '',
              pass_marks:
                s.pass_marks !== null && s.pass_marks !== undefined ? String(s.pass_marks) : '',
            },
          ])
        );
        for (const ex of fresh.exams) {
          if (ex.kind !== 'DIRECT') continue;
          if (ex.exam_type_id === activeExamIdNum || !dirtyByExam[ex.exam_type_id]) {
            next[ex.exam_type_id] = buildDraftRows(fresh, standardSubjects, coverage, ex.exam_type_id);
          } else {
            next[ex.exam_type_id] = (prev[ex.exam_type_id] || []).map((r) => {
              const meta = subjMeta.get(r.subject_id);
              return meta ? { ...r, ...meta } : r;
            });
          }
        }
        return next;
      });
      setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: false }));

      const examName = examNameById.get(activeExamIdNum) || `Exam ${activeExamIdNum}`;
      toast.success(`Saved ${examComponents.length} parts for ${examName}`);
      return fresh;
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to save max marks'));
      return null;
    } finally {
      setSaving(false);
    }
  };

  const handleCopyExamParts = async (explicitTargetId?: number) => {
    const targetId = explicitTargetId ?? Number(resolvedCopyTargetId);
    if (!activeScheme || isReadOnly || !activeExamIdNum || !targetId) return;

    const targetExamServer = activeScheme.exams.find((e) => e.exam_type_id === targetId);
    const targetHasSavedParts = (targetExamServer?.components?.length ?? 0) > 0;
    const targetHasDirtyParts = Boolean(dirtyByExam[targetId]);
    if (targetHasSavedParts || targetHasDirtyParts) {
      if (!window.confirm(t('rulebook.confirm_overwrite_exam'))) return;
    }

    const saved = await saveStep2ToBackend();
    if (!saved) return;

    setSaving(true);
    try {
      await resultSchemesApi.copyExamComponents(saved.id, activeExamIdNum, targetId, true);
      const fresh = await resultSchemesApi.get(saved.id);
      setActiveScheme(fresh);
      setDraftRowsByExam((prev) => ({
        ...prev,
        [activeExamIdNum]: buildDraftRows(fresh, standardSubjects, coverage, activeExamIdNum),
        [targetId]: buildDraftRows(fresh, standardSubjects, coverage, targetId),
      }));
      setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: false, [targetId]: false }));

      const copiedCount =
        fresh.exams.find((e) => e.exam_type_id === targetId)?.components.length ?? 0;
      const targetName = examNameById.get(targetId) || `Exam ${targetId}`;
      toast.success(`Copied ${copiedCount} parts to ${targetName}`);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to copy exam parts'));
    } finally {
      setSaving(false);
    }
  };

  // Step 3: Final Result Handlers
  const annualExamType = useMemo(
    () => examTypes.find((et) => isAnnualName(et.name)) || null,
    [examTypes]
  );

  const handleCreateAnnualExamType = async () => {
    setSaving(true);
    try {
      await resultApi.createExamType('Annual', 1.0, 'SEMESTER');
      const list = await resultApi.getExamTypes();
      setExamTypes(list || []);
      toast.success('Created Annual exam type');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to create Annual exam type'));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveFinalResult = async () => {
    if (!activeScheme || isReadOnly) return;
    const payload: FinalResultConfigPayload = {
      mode: finalMode,
      missing_source_policy: missingPolicy,
    };
    if (finalMode === 'OTHER') {
      payload.method = otherMethod;
      payload.subject_round_decimals = otherRoundDecimals;
      payload.subject_round_mode = otherRoundMode;
      payload.best_of_n = otherMethod === 'BEST_OF_N' ? otherBestOfN : null;
      payload.normalize_to = otherMethod === 'NORMALIZED_AVERAGE' ? otherNormalizeTo : null;
      payload.final_exam_type_id =
        otherFinalExamTypeId !== '' ? Number(otherFinalExamTypeId) : annualExamType?.id ?? null;
      payload.sources = otherSources;
    }

    setSaving(true);
    try {
      const updated = await resultSchemesApi.setFinalResult(activeScheme.id, payload);
      setActiveScheme(updated);
      syncFinalResultStateFromScheme(updated, examTypes);
      toast.success('Saved final result rule');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to save final result rule'));
    } finally {
      setSaving(false);
    }
  };

  const resetGroupEditor = () => {
    setEditingGroupId(null);
    setGroupForm({
      code: '',
      name_en: '',
      name_mr: '',
      counts_in_total: true,
      counts_in_pass: true,
      pass_marks: '',
      member_subject_ids: [],
    });
  };

  const handleEditGroup = (grp: SchemeSubjectGroupDTO) => {
    if (!activeScheme) return;
    const memberIds = activeScheme.subjects
      .filter((s) => s.group_id === grp.id)
      .map((s) => s.subject_id);
    setEditingGroupId(grp.id);
    setGroupForm({
      code: grp.code,
      name_en: grp.name_en,
      name_mr: grp.name_mr || '',
      counts_in_total: grp.counts_in_total,
      counts_in_pass: grp.counts_in_pass,
      pass_marks: grp.pass_marks !== null && grp.pass_marks !== undefined ? String(grp.pass_marks) : '',
      member_subject_ids: memberIds,
    });
  };

  const handleSaveGroup = async () => {
    if (!activeScheme || isReadOnly) return;
    if (!groupForm.code.trim() || !groupForm.name_en.trim()) {
      toast.error('Enter group code and English name');
      return;
    }
    if (groupForm.member_subject_ids.length < 2) {
      toast.error('Select at least 2 member subjects for the group');
      return;
    }
    setSaving(true);
    try {
      const payload = {
        code: groupForm.code.trim().toUpperCase(),
        name_en: groupForm.name_en.trim(),
        name_mr: groupForm.name_mr.trim() || null,
        counts_in_total: groupForm.counts_in_total,
        counts_in_pass: groupForm.counts_in_pass,
        pass_marks: groupForm.pass_marks.trim() === '' ? null : Number(groupForm.pass_marks),
        member_subject_ids: groupForm.member_subject_ids,
      };
      const updated = editingGroupId
        ? await resultSchemesApi.updateGroup(activeScheme.id, editingGroupId, payload)
        : await resultSchemesApi.createGroup(activeScheme.id, payload);
      setActiveScheme(updated);
      setDraftRowsByExam(buildAllExamDraftRows(updated, standardSubjects, coverage));
      setDirtyByExam({});
      resetGroupEditor();
      toast.success(editingGroupId ? 'Updated subject group' : 'Created subject group');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to save subject group'));
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteGroup = async (groupId: number) => {
    if (!activeScheme || isReadOnly) return;
    if (!window.confirm('Delete this subject group? Member subjects will remain as single subjects.')) {
      return;
    }
    setSaving(true);
    try {
      const updated = await resultSchemesApi.deleteGroup(activeScheme.id, groupId);
      setActiveScheme(updated);
      setDraftRowsByExam(buildAllExamDraftRows(updated, standardSubjects, coverage));
      setDirtyByExam({});
      if (editingGroupId === groupId) resetGroupEditor();
      toast.success('Deleted subject group');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to delete subject group'));
    } finally {
      setSaving(false);
    }
  };

  const handleRemoveUnassignedSubject = async (subjectId: number, subjectName: string) => {
    if (!activeScheme || isReadOnly) return;
    if (
      !window.confirm(
        `Remove "${subjectName}" from this draft rulebook? Any saved marks will stay untouched.`
      )
    ) {
      return;
    }
    setSaving(true);
    try {
      const updated = await resultSchemesApi.removeSubject(activeScheme.id, subjectId);
      setActiveScheme(updated);
      setDraftRowsByExam(buildAllExamDraftRows(updated, standardSubjects, coverage));
      setDirtyByExam({});
      toast.success(`Removed "${subjectName}" from rulebook`);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to remove subject from rulebook'));
    } finally {
      setSaving(false);
    }
  };

  const handleCreatePresetScale = async (
    name: string,
    basis: 'PERCENT' | 'MARKS',
    bands: GradeBandDTO[],
    assignToOverall = false
  ) => {
    if (!activeScheme || isReadOnly) return;
    setSaving(true);
    try {
      const created = await gradingScalesApi.create({ name, basis, bands });
      const list = await gradingScalesApi.list();
      setScales(list);
      if (assignToOverall) {
        const updated = await resultSchemesApi.update(activeScheme.id, {
          overall_scale_id: created.id,
        });
        setActiveScheme(updated);
      }
      setScaleDraftName(created.name);
      setScaleDraftBasis(created.basis);
      setScaleDraftBands(created.bands);
      setEditingNewScale(false);
      toast.success(`Created "${created.name}" grading scale`);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to create grading scale'));
    } finally {
      setSaving(false);
    }
  };

  // Step 4: Grade scale & pass rule
  const bandWarnings = useMemo(() => {
    const msgs: string[] = [];
    if (scaleDraftBands.length === 0) {
      msgs.push('Add at least one grade band');
      return msgs;
    }
    const mins = scaleDraftBands.map((b) => Number(b.min_value));
    if (new Set(mins).size !== mins.length) {
      msgs.push('Duplicate minimum values detected');
    }
    if (Math.min(...mins) > 0) {
      msgs.push(t('rulebook.gap_warning') || 'Gap detected in grade bands (must include 0)');
    }
    return msgs;
  }, [scaleDraftBands, t]);

  const percentScales = useMemo(() => scales.filter((s) => s.basis === 'PERCENT'), [scales]);
  const stdA1ScaleExists = useMemo(() => hasA1ToDScale(scales), [scales]);
  const std9AEExists = useMemo(
    () => scales.some((s) => s.name.trim().toUpperCase() === 'STD_9_OVERALL_A_E' || s.name.trim().toUpperCase() === 'STD_9'),
    [scales]
  );
  const std910UnitExists = useMemo(
    () => scales.some((s) => s.name.trim().toUpperCase() === 'STD_9_10_UNIT'),
    [scales]
  );
  const ws50Exists = useMemo(
    () => scales.some((s) => s.name.trim().toUpperCase() === 'STD_9_WS_50' || s.name.trim().toUpperCase() === 'STD_9_WS'),
    [scales]
  );
  const rspPe100Exists = useMemo(
    () => scales.some((s) => s.name.trim().toUpperCase() === 'STD_9_RSP_PE_100' || s.name.trim().toUpperCase() === 'STD_9_RSP_PE'),
    [scales]
  );

  useEffect(() => {
    if (activeScheme) {
      setPassPercentInput(String(activeScheme.pass_percent ?? ''));
    }
  }, [activeScheme?.id, activeScheme?.pass_percent]);

  const handleCommitPassPercent = async () => {
    if (!activeScheme || isReadOnly) return;
    const raw = passPercentInput.trim();
    if (raw === '') {
      toast.error('Pass percentage cannot be empty (enter a number from 0 to 100)');
      return;
    }
    const num = Number(raw);
    if (Number.isNaN(num) || num < 0 || num > 100) {
      toast.error('Pass percentage must be between 0 and 100');
      return;
    }
    if (num === Number(activeScheme.pass_percent)) return;
    try {
      const updated = await resultSchemesApi.update(activeScheme.id, { pass_percent: num });
      setActiveScheme(updated);
      setPassPercentInput(String(updated.pass_percent));
      toast.success('Saved pass percentage');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to update pass percentage'));
    }
  };

  const handleApplyScaleToSelected = () => {
    if (!activeExamIdNum || selectedSubjectIds.length === 0) return;
    if (!window.confirm('This applies to all exams of this rulebook')) return;
    const targetScaleId = bulkScaleId === '' ? null : Number(bulkScaleId);
    const selectedSet = new Set(selectedSubjectIds);
    setDraftRowsByExam((prev) => {
      const next: Record<number, DraftSubjectRow[]> = {};
      for (const [exIdStr, rows] of Object.entries(prev)) {
        next[Number(exIdStr)] = rows.map((r) =>
          selectedSet.has(r.subject_id) ? { ...r, grade_scale_id: targetScaleId } : r
        );
      }
      return next;
    });
    setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: true }));
    toast.success(`Applied scale to ${selectedSubjectIds.length} selected subject(s)`);
  };

  const handleClearNormalSubjectScales = () => {
    if (!activeExamIdNum) return;
    if (!window.confirm('This applies to all exams of this rulebook')) return;
    setDraftRowsByExam((prev) => {
      const next: Record<number, DraftSubjectRow[]> = {};
      for (const [exIdStr, rows] of Object.entries(prev)) {
        next[Number(exIdStr)] = rows.map((r) =>
          r.kind === 'SCORED' ? { ...r, grade_scale_id: null } : r
        );
      }
      return next;
    });
    setDirtyByExam((prev) => ({ ...prev, [activeExamIdNum]: true }));
    toast.success('Cleared own grade tables of normal subjects');
  };

  const handleCreateStdA1ToDScale = async () => {
    if (!activeScheme || isReadOnly) return;
    setSaving(true);
    try {
      const existingByName = scales.find((s) => s.name === 'STD_1_8');
      const name = existingByName ? 'Standard A1 to D' : 'STD_1_8';
      const created = await gradingScalesApi.create({
        name,
        basis: 'PERCENT',
        bands: STD_A1_D_BANDS,
      });
      const list = await gradingScalesApi.list();
      setScales(list);
      const updated = await resultSchemesApi.update(activeScheme.id, {
        overall_scale_id: created.id,
      });
      setActiveScheme(updated);
      setScaleDraftName(created.name);
      setScaleDraftBasis(created.basis);
      setScaleDraftBands(created.bands);
      setEditingNewScale(false);
      toast.success('Created standard A1 to D scale');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to create standard A1 to D scale'));
    } finally {
      setSaving(false);
    }
  };

  const handleSelectScale = async (scaleId: number) => {
    if (!activeScheme || isReadOnly) return;
    const found = scales.find((s) => s.id === scaleId);
    if (found) {
      setScaleDraftName(found.name);
      setScaleDraftBasis(found.basis);
      setScaleDraftBands(found.bands);
      setEditingNewScale(false);
    }
    setSaving(true);
    try {
      const updated = await resultSchemesApi.update(activeScheme.id, {
        overall_scale_id: scaleId,
      });
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to select scale'));
    } finally {
      setSaving(false);
    }
  };

  const handleSaveScale = async () => {
    if (!activeScheme || isReadOnly) return;
    const trimmedName = scaleDraftName.trim();
    if (!trimmedName) {
      toast.error('Enter a scale name');
      return;
    }
    const isCreating = editingNewScale || !activeScheme.overall_scale_id;
    const duplicate = scales.find(
      (s) =>
        s.name.trim().toLowerCase() === trimmedName.toLowerCase() &&
        (isCreating || s.id !== activeScheme.overall_scale_id)
    );
    if (duplicate) {
      toast.error(`A grading scale named "${duplicate.name}" already exists. Choose a different name.`);
      return;
    }
    setSaving(true);
    try {
      let saved: GradingScaleDTO;
      if (isCreating) {
        saved = await gradingScalesApi.create({
          name: trimmedName,
          basis: scaleDraftBasis,
          bands: scaleDraftBands,
        });
      } else {
        saved = await gradingScalesApi.update(activeScheme.overall_scale_id!, {
          name: trimmedName,
          basis: scaleDraftBasis,
          bands: scaleDraftBands,
        });
      }
      const list = await gradingScalesApi.list();
      setScales(list);
      const updated = await resultSchemesApi.update(activeScheme.id, {
        overall_scale_id: saved.id,
      });
      setActiveScheme(updated);
      setEditingNewScale(false);
      toast.success('Saved grading scale');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Failed to save grading scale'));
    } finally {
      setSaving(false);
    }
  };

  // Step 5: Validate, Test Calculate, Preview, Activate
  const handleValidate = async () => {
    if (!activeScheme) return;
    setSaving(true);
    try {
      const res = await resultSchemesApi.validate(activeScheme.id);
      setValidation(res);
    } catch (err) {
      toast.error(getApiErrorMessage(err, 'Validation request failed'));
    } finally {
      setSaving(false);
    }
  };

  const handleRunTestCalculate = async () => {
    if (!activeScheme || !testExamId) return;
    const payloadMarks: Record<
      number,
      Record<number, Record<string, { marks_obtained: number | null; mark_status: string }>>
    > = {};
    for (const [exIdStr, subjMap] of Object.entries(testMarks)) {
      const exId = Number(exIdStr);
      payloadMarks[exId] = {};
      for (const [sIdStr, compMap] of Object.entries(subjMap)) {
        const sId = Number(sIdStr);
        payloadMarks[exId][sId] = {};
        for (const [code, cell] of Object.entries(compMap)) {
          payloadMarks[exId][sId][code] = {
            marks_obtained:
              cell.mark_status === 'ENTERED' && cell.marks_obtained !== ''
                ? Number(cell.marks_obtained)
                : null,
            mark_status: cell.mark_status,
          };
        }
      }
    }
    setSaving(true);
    try {
      const out = await resultSchemesApi.testCalculate(activeScheme.id, {
        exam_type_id: Number(testExamId),
        marks: payloadMarks,
      });
      setTestOutput(out);
      await handleValidate();
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Test calculation failed'));
    } finally {
      setSaving(false);
    }
  };

  const handleRunPreview = async () => {
    if (!activeScheme || !previewClassId || !previewExamId) return;
    setSaving(true);
    try {
      const data = await resultSchemesApi.preview(
        activeScheme.id,
        Number(previewClassId),
        Number(previewExamId)
      );
      setPreviewData(data);
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Preview failed'));
    } finally {
      setSaving(false);
    }
  };

  const handleActivate = async () => {
    if (!activeScheme || isReadOnly) return;
    setSaving(true);
    try {
      const activated = await resultSchemesApi.activate(activeScheme.id);
      setActiveScheme(activated);
      await loadSchemesForSelection();
      toast.success('Rulebook activated');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'Activation failed'));
    } finally {
      setSaving(false);
    }
  };

  const standardClasses = useMemo(
    () => classes.filter((c) => c.class_name === (activeScheme?.class_name || selectedStandard)),
    [classes, activeScheme, selectedStandard]
  );

  const orderedStep1ExamTypes = useMemo(() => {
    return [...examTypes]
      .filter((et) => !isAnnualName(et.name))
      .sort((a, b) => examSortRank(a.name) - examSortRank(b.name));
  }, [examTypes]);

  const directExams = activeScheme?.exams.filter((e) => e.kind === 'DIRECT') || [];
  const examNameById = new Map(examTypes.map((e) => [e.id, e.name]));
  const subjectNameById = useMemo(() => {
    const map = new Map<number, string>();
    for (const s of standardSubjects) map.set(s.subject_id, s.subject_name);
    for (const c of coverage) if (!map.has(c.subject_id)) map.set(c.subject_id, c.subject_name);
    return map;
  }, [standardSubjects, coverage]);

  // ── START SCREEN ──────────────────────────────────────────────────────────
  if (!activeScheme) {
    return (
      <div className="space-y-6 animate-hero-enter">
        <div className="border-b border-[#E2E8F0] dark:border-[#253044] pb-5">
          <h1 className="font-heading text-2xl md:text-3xl font-extrabold tracking-tight text-[#0F172A] dark:text-[#F8FAFC]">
            {t('rulebook.title')}
          </h1>
          <p className="text-xs md:text-sm text-[#475569] dark:text-[#94A3B8] mt-1">
            {t('rulebook.subtitle')}
          </p>
        </div>

        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 shadow-sm space-y-5">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div>
              <label className="block text-xs font-bold text-[#475569] dark:text-[#94A3B8] mb-1.5">
                {t('rulebook.standard')}
              </label>
              <select
                value={selectedStandard}
                onChange={(e) => setSelectedStandard(e.target.value)}
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-sm font-semibold"
              >
                {STANDARDS.map((s) => (
                  <option key={s} value={s}>
                    Std {s}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold text-[#475569] dark:text-[#94A3B8] mb-1.5">
                {t('rulebook.academic_year')}
              </label>
              <select
                value={selectedYear}
                onChange={(e) => setSelectedYear(e.target.value)}
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-sm font-semibold"
              >
                {academicYears.map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={handleQuickSetup}
                disabled={saving}
                className="inline-flex items-center gap-2 h-10 px-4 rounded-xl bg-emerald-600 text-white text-xs font-bold hover:bg-emerald-700 disabled:opacity-50"
              >
                <Play className="h-4 w-4" />
                Quick setup
              </button>
              <button
                type="button"
                onClick={handleCreateNewScheme}
                disabled={saving}
                className="inline-flex items-center gap-2 h-10 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold hover:bg-blue-700 disabled:opacity-50"
              >
                <Plus className="h-4 w-4" />
                {t('rulebook.new_scheme')}
              </button>
              <button
                type="button"
                onClick={() => setShowCopyModal(true)}
                className="inline-flex items-center gap-2 h-10 px-4 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-xs font-bold hover:bg-slate-50 dark:hover:bg-[#161D29]"
              >
                <Copy className="h-4 w-4" />
                {t('rulebook.copy_scheme')}
              </button>
              <button
                type="button"
                onClick={handlePrepareNextAcademicYear}
                disabled={saving}
                className="inline-flex items-center gap-2 h-10 px-4 rounded-xl border border-emerald-300 text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-950/30 text-xs font-bold hover:bg-emerald-100 disabled:opacity-50"
              >
                Prepare next academic year
              </button>
            </div>
          </div>

          {loadingList ? (
            <div className="py-10 text-center text-sm text-[#475569]">
              <Loader2 className="h-5 w-5 animate-spin inline mr-2" />
              Loading versions...
            </div>
          ) : schemes.length === 0 ? (
            <div className="py-10 text-center text-sm text-[#475569] dark:text-[#94A3B8] border border-dashed border-[#CBD5E1] dark:border-[#253044] rounded-xl">
              No rulebooks found for Std {selectedStandard} ({selectedYear}). Click New to create one.
            </div>
          ) : (
            <div className="divide-y divide-[#E2E8F0] dark:divide-[#253044] border border-[#E2E8F0] dark:border-[#253044] rounded-xl overflow-hidden">
              {schemes.map((sch) => (
                <div
                  key={sch.id}
                  className="flex items-center justify-between p-4 hover:bg-slate-50 dark:hover:bg-[#161D29] cursor-pointer"
                  onClick={() => openScheme(sch.id)}
                >
                  <div>
                    <div className="font-bold text-sm text-[#0F172A] dark:text-[#F8FAFC]">
                      {sch.name || `Std ${sch.class_name} v${sch.version}`}
                    </div>
                    <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
                      Version {sch.version} • Pass {sch.pass_percent}% • {sch.rounding_mode}
                    </div>
                  </div>
                  <span
                    className={`px-2.5 py-1 rounded-lg text-xs font-bold border ${statusBadgeClass(
                      sch.status
                    )}`}
                  >
                    {sch.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        {showCopyModal && (
          <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
            <div className="bg-white dark:bg-[#10151F] rounded-2xl border border-[#E2E8F0] dark:border-[#253044] p-6 max-w-md w-full space-y-4">
              <h2 className="font-heading text-lg font-bold">{t('rulebook.copy_scheme')}</h2>
              <select
                value={copySourceId}
                onChange={(e) => setCopySourceId(e.target.value ? Number(e.target.value) : '')}
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-sm"
              >
                <option value="">Select source rulebook</option>
                {allSchemes.map((s) => (
                  <option key={s.id} value={s.id}>
                    Std {s.class_name} ({s.academic_year}) v{s.version} [{s.status}]
                  </option>
                ))}
              </select>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowCopyModal(false)}
                  className="h-9 px-4 rounded-xl border text-xs font-bold"
                >
                  {t('common.cancel')}
                </button>
                <button
                  type="button"
                  onClick={handleCopyScheme}
                  disabled={!copySourceId || saving}
                  className="h-9 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold disabled:opacity-50"
                >
                  Copy as draft
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  }

  // ── WIZARD STEPS ──────────────────────────────────────────────────────────
  const stepTabs = [
    { id: 1, label: `1. ${t('rulebook.step_exams')}` },
    { id: 2, label: `2. ${t('rulebook.step_parts')}` },
    { id: 3, label: `3. ${t('rulebook.step_final_result')}` },
    { id: 4, label: `4. ${t('rulebook.step_grades')}` },
    { id: 5, label: `5. ${t('rulebook.step_check')}` },
  ];

  const sem1Exam = activeScheme.exams.find((e) => isSem1Name(examNameById.get(e.exam_type_id) || ''));
  const sem2Exam = activeScheme.exams.find((e) => isSem2Name(examNameById.get(e.exam_type_id) || ''));
  const ut1Exam = activeScheme.exams.find((e) => {
    const n = normName(examNameById.get(e.exam_type_id) || '');
    return n === 'unit test 1' || n === 'ut 1' || n === 'ut1' || n === 'unit test i';
  });
  const ut2Exam = activeScheme.exams.find((e) => {
    const n = normName(examNameById.get(e.exam_type_id) || '');
    return n === 'unit test 2' || n === 'ut 2' || n === 'ut2' || n === 'unit test ii';
  });
  const copyTargetOptions = directExams.filter((ex) => ex.exam_type_id !== Number(selectedExamTypeId));
  const resolvedCopyTargetId =
    copyExamTargetId !== ''
      ? copyExamTargetId
      : sem1Exam && Number(selectedExamTypeId) === sem1Exam.exam_type_id && sem2Exam
      ? sem2Exam.exam_type_id
      : ut1Exam && Number(selectedExamTypeId) === ut1Exam.exam_type_id && ut2Exam
      ? ut2Exam.exam_type_id
      : '';

  return (
    <div className="space-y-6 animate-hero-enter">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E2E8F0] dark:border-[#253044] pb-4">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={handleBackToList}
            className="h-9 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-xs font-bold inline-flex items-center gap-1.5"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            {t('rulebook.back_to_list')}
          </button>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="font-heading text-xl font-extrabold">
                {activeScheme.name || `Std ${activeScheme.class_name} v${activeScheme.version}`}
              </h1>
              <span
                className={`px-2 py-0.5 rounded-md text-xs font-bold border ${statusBadgeClass(
                  activeScheme.status
                )}`}
              >
                {activeScheme.status}
              </span>
            </div>
            <p className="text-xs text-[#475569] dark:text-[#94A3B8]">
              Std {activeScheme.class_name} • {activeScheme.academic_year} • Version{' '}
              {activeScheme.version}
            </p>
          </div>
        </div>

        {isReadOnly && (
          <button
            type="button"
            onClick={handleCreateNewVersionFromActive}
            disabled={saving}
            className="inline-flex items-center gap-2 h-10 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold"
          >
            <Copy className="h-4 w-4" />
            {t('rulebook.create_new_version')}
          </button>
        )}
      </div>

      {isReadOnly && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-900/40 px-4 py-3 text-xs font-medium text-amber-800 dark:text-amber-300 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {t('rulebook.read_only_notice')}
        </div>
      )}

      {/* Stepper */}
      <div className="flex flex-wrap gap-2">
        {stepTabs.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => handleStepChange(tab.id)}
            className={`px-4 py-2 rounded-xl text-xs font-bold border transition-colors ${
              step === tab.id
                ? 'bg-[#1769FF] text-white border-[#1769FF]'
                : 'bg-white dark:bg-[#10151F] border-[#E2E8F0] dark:border-[#253044] text-[#475569] dark:text-[#94A3B8]'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* STEP 1: EXAMS */}
      {step === 1 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-heading text-base font-bold">{t('rulebook.step_exams')}</h2>
            <label className="inline-flex items-center gap-2 text-xs font-bold cursor-pointer">
              <input
                type="checkbox"
                checked={step1AdvancedOpen}
                onChange={(e) => setStep1AdvancedOpen(e.target.checked)}
                className="h-4 w-4 rounded"
              />
              <span>Use a different grade table for an exam</span>
            </label>
          </div>
          <div className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
            {orderedStep1ExamTypes.map((et) => {
              const configured = activeScheme.exams.find((e) => e.exam_type_id === et.id);
              return (
                <div key={et.id} className="py-3 flex flex-wrap items-center justify-between gap-4">
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(configured)}
                      disabled={isReadOnly || saving}
                      onChange={(e) => handleToggleExam(et, e.target.checked)}
                      className="h-4 w-4 rounded"
                    />
                    <span className="text-sm font-semibold">{et.name}</span>
                  </label>
                  <div className="flex flex-wrap items-center gap-4">
                    {configured && (
                      <>
                        <div className="flex flex-col gap-0.5">
                          <label
                            title={t('rulebook.show_pass_fail_tooltip')}
                            className="flex items-center gap-2 text-xs font-medium text-[#475569] dark:text-[#94A3B8] cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={configured.show_pass_fail !== false}
                              disabled={isReadOnly || saving}
                              title={t('rulebook.show_pass_fail_tooltip')}
                              onChange={(e) =>
                                handleToggleExamShowPassFail(et.id, e.target.checked)
                              }
                              className="h-4 w-4 rounded"
                            />
                            <span>{t('rulebook.show_pass_fail')}</span>
                          </label>
                          <span className="text-[11px] text-[#64748B] dark:text-[#94A3B8] pl-6">
                            Only shows or hides the Pass/Fail column of this exam. Pass marks per subject are in Step 2, extra columns.
                          </span>
                        </div>
                        {step1AdvancedOpen && (
                          <div className="flex items-center gap-1.5">
                            <span className="text-[11px] font-semibold text-[#475569] dark:text-[#94A3B8]">
                              Grade scale for this exam:
                            </span>
                            <select
                              value={configured.grade_scale_id ?? ''}
                              disabled={isReadOnly || saving}
                              onChange={(e) =>
                                handleChangeExamGradeScale(
                                  et.id,
                                  e.target.value ? Number(e.target.value) : null
                                )
                              }
                              className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs"
                            >
                              <option value="">Same as rulebook scale</option>
                              {percentScales.map((sc) => (
                                <option key={sc.id} value={sc.id}>
                                  {sc.name}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </>
                    )}
                    {configured?.is_final && (
                      <span className="px-2 py-0.5 rounded-md bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs font-bold">
                        Final
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* STEP 2: MAX MARKS */}
      {step === 2 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
            Grade tables: the closest wins. Subject table, then exam table, then the Step 4 table. Each is saved separately.
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              {directExams.map((ex) => {
                const tabDirty = Boolean(dirtyByExam[ex.exam_type_id]);
                return (
                  <button
                    key={ex.exam_type_id}
                    type="button"
                    onClick={() => handleSelectStep2ExamTab(ex.exam_type_id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-bold border ${
                      Number(selectedExamTypeId) === ex.exam_type_id
                        ? 'bg-blue-50 text-[#1769FF] border-blue-200 dark:bg-blue-950/50 dark:border-blue-800'
                        : 'border-[#E2E8F0] dark:border-[#253044]'
                    }`}
                  >
                    {examNameById.get(ex.exam_type_id) || `Exam ${ex.exam_type_id}`}
                    {tabDirty ? ' *' : ''}
                  </button>
                );
              })}
            </div>

            {!isReadOnly && selectedExamTypeId && (
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1">
                  <select
                    value={resolvedCopyTargetId}
                    onChange={(e) =>
                      setCopyExamTargetId(e.target.value ? Number(e.target.value) : '')
                    }
                    className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs"
                  >
                    <option value="">Target exam</option>
                    {copyTargetOptions.map((ex) => (
                      <option key={ex.exam_type_id} value={ex.exam_type_id}>
                        {examNameById.get(ex.exam_type_id) || ex.exam_type_id}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => {
                      if (!resolvedCopyTargetId) return;
                      const tid = Number(resolvedCopyTargetId);
                      if (copyExamTargetId === '') setCopyExamTargetId(tid);
                      handleCopyExamParts(tid);
                    }}
                    disabled={!resolvedCopyTargetId || saving}
                    className="h-8 px-3 rounded-lg border text-xs font-bold disabled:opacity-50"
                  >
                    {t('rulebook.copy_to_exam')}
                  </button>
                </div>

                <button
                  type="button"
                  onClick={handleResetStandardOrder}
                  disabled={saving || draftRows.length === 0}
                  className="h-8 px-3 rounded-lg border text-xs font-bold disabled:opacity-50"
                >
                  {t('rulebook.reset_standard_order')}
                </button>

                <button
                  type="button"
                  onClick={saveStep2ToBackend}
                  disabled={saving}
                  className="h-8 px-3 rounded-lg bg-[#1769FF] text-white text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Save className="h-3.5 w-3.5" />
                  {t('rulebook.save_max_marks')}
                  {currentExamDirty ? ' *' : ''}
                </button>
              </div>
            )}
          </div>

          {isStep2Dirty && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 dark:bg-amber-950/30 px-3 py-2 text-xs font-semibold text-amber-800 dark:text-amber-300 flex items-center gap-2">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
              <span>{t('rulebook.unsaved_changes_notice')}</span>
            </div>
          )}

          {coverageWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 dark:bg-amber-950/30 p-3 text-xs text-amber-800 dark:text-amber-300 space-y-1">
              {coverageWarnings.map((w, i) => (
                <div key={i} className="flex items-center gap-2">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {/* Subject Groups Section (Std 9+ paired subjects like Maths-1 + Maths-2 -> Mathematics) */}
          {draftRows.length > 0 && (
            <div className="rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-bold text-[#0F172A] dark:text-[#F8FAFC]">
                    {t('rulebook.subject_groups')}
                  </div>
                  <div className="text-[11px] text-[#475569] dark:text-[#94A3B8]">
                    {t('rulebook.subject_groups_desc')}
                  </div>
                </div>
                {editingGroupId && (
                  <button
                    type="button"
                    onClick={resetGroupEditor}
                    className="h-7 px-2.5 rounded-lg border text-[11px] font-bold"
                  >
                    Cancel edit
                  </button>
                )}
              </div>

              {(activeScheme?.groups || []).length > 0 && (
                <div className="flex flex-wrap gap-2">
                  {(activeScheme?.groups || []).map((grp) => {
                    const members = draftRows.filter((r) => r.group_id === grp.id);
                    const grpTotal = groupRowTotals.get(grp.id) ?? 0;
                    return (
                      <div
                        key={grp.id}
                        className="rounded-lg border border-blue-200 dark:border-blue-800/60 bg-white dark:bg-[#10151F] px-3 py-2 text-xs flex items-center gap-3"
                      >
                        <div>
                          <div className="font-bold text-[#0F172A] dark:text-[#F8FAFC]">
                            {grp.name_en}
                            {grp.name_mr ? ` / ${grp.name_mr}` : ''}{' '}
                            <span className="font-mono text-[10px] text-[#475569]">({grp.code})</span>
                          </div>
                          <div className="text-[11px] text-[#475569] dark:text-[#94A3B8]">
                            {members.map((m) => m.subject_name).join(' + ') || 'No members'} • Total max:{' '}
                            <span className="font-bold">{grpTotal}</span>
                            {grp.pass_marks !== null && grp.pass_marks !== undefined
                              ? ` • Pass: ${grp.pass_marks}`
                              : ''}
                          </div>
                        </div>
                        {!isReadOnly && (
                          <div className="flex items-center gap-1">
                            <button
                              type="button"
                              onClick={() => handleEditGroup(grp)}
                              className="h-7 px-2 rounded border text-[11px] font-semibold"
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDeleteGroup(grp.id)}
                              className="h-7 px-2 rounded border border-red-200 text-red-600 text-[11px] font-semibold"
                            >
                              Delete
                            </button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}

              {!isReadOnly && (
                <div className="grid grid-cols-1 md:grid-cols-6 gap-2 items-end pt-1">
                  <div>
                    <label className="block text-[11px] font-bold mb-1">Group Code</label>
                    <input
                      type="text"
                      value={groupForm.code}
                      onChange={(e) => setGroupForm((p) => ({ ...p, code: e.target.value.toUpperCase() }))}
                      placeholder="MATH_GRP"
                      className="w-full h-8 px-2 rounded-lg border bg-white dark:bg-[#0F172A] text-xs font-mono"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold mb-1">Name (English)</label>
                    <input
                      type="text"
                      value={groupForm.name_en}
                      onChange={(e) => setGroupForm((p) => ({ ...p, name_en: e.target.value }))}
                      placeholder="Mathematics"
                      className="w-full h-8 px-2 rounded-lg border bg-white dark:bg-[#0F172A] text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold mb-1">Name (Marathi)</label>
                    <input
                      type="text"
                      value={groupForm.name_mr}
                      onChange={(e) => setGroupForm((p) => ({ ...p, name_mr: e.target.value }))}
                      placeholder="गणित"
                      className="w-full h-8 px-2 rounded-lg border bg-white dark:bg-[#0F172A] text-xs"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold mb-1">Pass marks</label>
                    <input
                      type="number"
                      min={0}
                      value={groupForm.pass_marks}
                      onChange={(e) => setGroupForm((p) => ({ ...p, pass_marks: e.target.value }))}
                      placeholder="35"
                      className="w-full h-8 px-2 rounded-lg border bg-white dark:bg-[#0F172A] text-xs"
                    />
                  </div>
                  <div className="flex flex-col gap-1 text-[11px]">
                    <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                      <input
                        type="checkbox"
                        checked={groupForm.counts_in_total}
                        onChange={(e) =>
                          setGroupForm((p) => ({ ...p, counts_in_total: e.target.checked }))
                        }
                      />
                      <span>{t('rulebook.counts_in_total')}</span>
                    </label>
                    <label className="inline-flex items-center gap-1.5 font-semibold cursor-pointer">
                      <input
                        type="checkbox"
                        checked={groupForm.counts_in_pass}
                        onChange={(e) =>
                          setGroupForm((p) => ({ ...p, counts_in_pass: e.target.checked }))
                        }
                      />
                      <span>{t('rulebook.counts_in_pass')}</span>
                    </label>
                  </div>
                  <div>
                    <button
                      type="button"
                      onClick={handleSaveGroup}
                      disabled={saving}
                      className="w-full h-8 px-3 rounded-lg bg-[#1769FF] text-white text-xs font-bold inline-flex items-center justify-center gap-1 disabled:opacity-50"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      {editingGroupId ? 'Update group' : 'Create group'}
                    </button>
                  </div>
                  <div className="md:col-span-6 flex flex-wrap gap-2 pt-1">
                    <span className="text-[11px] font-bold self-center mr-1">Members:</span>
                    {draftRows.map((r) => {
                      const inOtherGroup = Boolean(r.group_id && r.group_id !== editingGroupId);
                      const checked = groupForm.member_subject_ids.includes(r.subject_id);
                      return (
                        <label
                          key={r.subject_id}
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-md border text-[11px] cursor-pointer ${
                            checked
                              ? 'bg-blue-50 border-blue-300 text-[#1769FF] font-bold'
                              : 'bg-white dark:bg-[#0F172A] border-[#E2E8F0] dark:border-[#253044]'
                          } ${inOtherGroup ? 'opacity-40 cursor-not-allowed' : ''}`}
                        >
                          <input
                            type="checkbox"
                            disabled={inOtherGroup}
                            checked={checked}
                            onChange={(e) => {
                              setGroupForm((p) => ({
                                ...p,
                                member_subject_ids: e.target.checked
                                  ? [...p.member_subject_ids, r.subject_id]
                                  : p.member_subject_ids.filter((id) => id !== r.subject_id),
                              }));
                            }}
                          />
                          <span>{r.subject_name}</span>
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {!selectedExamTypeId ? (
            <div className="py-8 text-center text-sm text-[#475569]">
              Enable at least one exam in Step 1 first.
            </div>
          ) : draftRows.length === 0 ? (
            <div className="py-8 text-center text-sm text-[#475569] border border-dashed rounded-xl">
              {t('rulebook.no_standard_subjects')}
            </div>
          ) : (
            <>
              {activeSchemeExam && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] px-3 py-2">
                  <label className="flex items-center gap-2 text-xs font-semibold text-[#0F172A] dark:text-[#F8FAFC]">
                    <span>Grade table for this exam (this exam only):</span>
                    <select
                      value={activeSchemeExam.grade_scale_id ?? ''}
                      disabled={isReadOnly || saving}
                      onChange={(e) =>
                        handleChangeExamGradeScale(
                          activeSchemeExam.exam_type_id,
                          e.target.value ? Number(e.target.value) : null
                        )
                      }
                      className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs font-normal"
                    >
                      <option value="">Same as rulebook table</option>
                      {percentScales.map((sc) => (
                        <option key={sc.id} value={sc.id}>
                          {sc.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  {!activeExamShowPassFail && (
                    <span className="text-[11px] font-medium text-[#475569] dark:text-[#94A3B8]">
                      Unit tests show only the overall grade, set the table above
                    </span>
                  )}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] px-3 py-2">
                <label className="inline-flex items-center gap-2 text-xs font-bold cursor-pointer">
                  <input
                    type="checkbox"
                    checked={advancedOptionsOpen}
                    onChange={(e) => {
                      const nextVal = e.target.checked;
                      setAdvancedOptionsOpen(nextVal);
                      if (activeScheme) {
                        setExtraColsByScheme((prev) => ({
                          ...prev,
                          [activeScheme.id]: nextVal,
                        }));
                      }
                    }}
                    className="h-4 w-4 rounded"
                  />
                  <span>Show extra columns (pass marks, can fail, own grade table, alternate subject)</span>
                </label>

                {!isReadOnly && advancedOptionsOpen && (
                  activeExamShowPassFail ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[11px] font-semibold text-[#475569] dark:text-[#94A3B8]">
                        {selectedSubjectIds.length} selected
                      </span>
                      <select
                        value={bulkScaleId}
                        onChange={(e) => setBulkScaleId(e.target.value)}
                        className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#0F172A] text-xs"
                      >
                        <option value="">Same as rulebook table</option>
                        {scales.map((sc) => (
                          <option key={sc.id} value={sc.id}>
                            {sc.name} ({sc.basis})
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        disabled={saving || selectedSubjectIds.length === 0}
                        onClick={handleApplyScaleToSelected}
                        className="h-8 px-3 rounded-lg border bg-white dark:bg-[#0F172A] text-xs font-bold disabled:opacity-40"
                      >
                        Apply scale to selected subjects
                      </button>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={handleClearNormalSubjectScales}
                        className="h-8 px-3 rounded-lg border border-amber-300 text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-950/30 text-xs font-bold disabled:opacity-40"
                      >
                        Clear own tables of normal subjects
                      </button>
                    </div>
                  ) : (
                    <span className="text-[11px] font-medium text-[#475569] dark:text-[#94A3B8]">
                      Unit tests show only the overall grade, set the table above
                    </span>
                  )
                )}
              </div>

              <div className="overflow-x-auto border border-[#E2E8F0] dark:border-[#253044] rounded-xl">
                <table className="w-full text-left border-collapse text-xs">
                  <thead>
                    <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                      <th className="p-3 w-8">
                        <input
                          type="checkbox"
                          checked={
                            draftRows.length > 0 &&
                            draftRows.every((r) => selectedSubjectIds.includes(r.subject_id))
                          }
                          onChange={(e) =>
                            setSelectedSubjectIds(
                              e.target.checked ? draftRows.map((r) => r.subject_id) : []
                            )
                          }
                          className="h-4 w-4 rounded"
                          aria-label="Select all subjects"
                        />
                      </th>
                      <th className="p-3 font-bold">Subject</th>
                      {advancedOptionsOpen && <th className="p-3 font-bold">Kind & Scale</th>}
                      <th className="p-3 font-bold">{t('rulebook.part_template')}</th>
                      <th className="p-3 font-bold">Parts & Max marks</th>
                      <th className="p-3 font-bold">{t('rulebook.row_total')}</th>
                      <th className="p-3 font-bold">{t('rulebook.counts_in_total')}</th>
                      {advancedOptionsOpen && activeExamShowPassFail && (
                        <th
                          className="p-3 font-bold"
                          title={t('rulebook.counts_in_pass_tooltip')}
                        >
                          {t('rulebook.counts_in_pass')}
                        </th>
                      )}
                      {advancedOptionsOpen && (
                        <th
                          className="p-3 font-bold"
                          title={t('rulebook.alternate_group_tooltip')}
                        >
                          {t('rulebook.alternate_group')}
                        </th>
                      )}
                      {advancedOptionsOpen && activeExamShowPassFail && (
                        <th className="p-3 font-bold">{t('rulebook.pass_marks')}</th>
                      )}
                      <th className="p-3 font-bold">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
                    {draftRows.map((row, rowIdx) => {
                      const rowTotal = row.parts.reduce((acc, p) => {
                        const n = Number(p.max_marks);
                        return acc + (!Number.isNaN(n) && n > 0 ? n : 0);
                      }, 0);
                      const rowErrors = getRowValidationErrors(row);
                      const prevRow = rowIdx > 0 ? draftRows[rowIdx - 1] : null;
                      const grpObj = row.group_id ? activeGroupById.get(row.group_id) || null : null;
                      const isFirstInGroup = Boolean(grpObj && prevRow?.group_id !== row.group_id);
                      const colCount = advancedOptionsOpen
                        ? activeExamShowPassFail
                          ? 11
                          : 9
                        : 7;
                      const isGradeOnly = row.kind === 'GRADE_ONLY';
                      const showOwnScaleDropdown =
                        activeExamShowPassFail &&
                        (isGradeOnly || advancedOptionsOpen || row.grade_scale_id != null);

                      return (
                        <React.Fragment key={row.subject_id}>
                          {isFirstInGroup && grpObj && (
                            <tr className="bg-blue-50/70 dark:bg-blue-950/30 border-t-2 border-blue-200 dark:border-blue-800/60">
                              <td colSpan={colCount} className="px-3 py-2">
                                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                                  <div className="font-bold text-[#1769FF]">
                                    Group: {grpObj.name_en}
                                    {grpObj.name_mr ? ` / ${grpObj.name_mr}` : ''}{' '}
                                    <span className="font-mono text-[10px]">({grpObj.code})</span>
                                  </div>
                                  <div className="font-bold text-[#0F172A] dark:text-[#F8FAFC]">
                                    Group Max Total: {groupRowTotals.get(grpObj.id) ?? 0}
                                    {grpObj.pass_marks !== null && grpObj.pass_marks !== undefined
                                      ? ` • Pass: ${grpObj.pass_marks}`
                                      : ''}
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        <tr className="align-top">
                          <td className="p-3 w-8">
                            <input
                              type="checkbox"
                              checked={selectedSubjectIds.includes(row.subject_id)}
                              onChange={(e) =>
                                setSelectedSubjectIds((prev) =>
                                  e.target.checked
                                    ? [...prev, row.subject_id]
                                    : prev.filter((id) => id !== row.subject_id)
                                )
                              }
                              className="h-4 w-4 rounded"
                              aria-label={`Select ${row.subject_name}`}
                            />
                          </td>
                          <td className="p-3 min-w-[170px]">
                            <div className="font-semibold text-sm text-[#0F172A] dark:text-[#F8FAFC]">
                              {row.subject_name}
                            </div>
                            <div className="flex flex-wrap gap-1 mt-1">
                              {row.code && (
                                <span className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-[#161D29] text-[10px] font-mono">
                                  {row.code}
                                </span>
                              )}
                              {row.divisions.map((d) => (
                                <span
                                  key={d}
                                  className="px-1.5 py-0.5 rounded bg-blue-50 dark:bg-blue-950/40 text-[#1769FF] text-[10px] font-bold"
                                >
                                  {d}
                                </span>
                              ))}
                            </div>
                            {row.unassignedWarning && (
                              <div className="mt-1 space-y-1">
                                <div className="text-[11px] text-amber-600 font-semibold flex items-center gap-1">
                                  <AlertTriangle className="h-3 w-3 shrink-0" />
                                  {t('rulebook.unassigned_subject_warning')}
                                </div>
                                {!isReadOnly && (
                                  <button
                                    type="button"
                                    disabled={saving}
                                    onClick={() =>
                                      handleRemoveUnassignedSubject(row.subject_id, row.subject_name)
                                    }
                                    className="h-6 px-2 rounded border border-red-200 text-red-600 text-[11px] font-bold hover:bg-red-50"
                                  >
                                    {t('rulebook.remove_from_rulebook')}
                                  </button>
                                )}
                              </div>
                            )}
                            {rowErrors.length > 0 && (
                              <div className="mt-1 space-y-0.5">
                                {rowErrors.map((errMsg, idx) => (
                                  <div key={idx} className="text-[11px] text-red-600 font-medium">
                                    {errMsg}
                                  </div>
                                ))}
                              </div>
                            )}
                          </td>
                          {advancedOptionsOpen && (
                            <td className="p-3 min-w-[140px] space-y-1">
                              <select
                                value={row.kind}
                                disabled={isReadOnly || saving || Boolean(row.group_id)}
                                onChange={(e) => {
                                  const nextKind = e.target.value as 'SCORED' | 'GRADE_ONLY';
                                  updateSubjectRuleAcrossExams(row.subject_id, {
                                    kind: nextKind,
                                    counts_in_total: nextKind === 'GRADE_ONLY' ? false : row.counts_in_total,
                                    counts_in_pass: nextKind === 'GRADE_ONLY' ? false : row.counts_in_pass,
                                    show_grade: nextKind === 'GRADE_ONLY' ? true : row.show_grade,
                                  });
                                }}
                                className="w-full h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs"
                              >
                                <option value="SCORED">Scored</option>
                                <option value="GRADE_ONLY">Grade only</option>
                              </select>
                              <label className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[#475569] dark:text-[#94A3B8] cursor-pointer pt-1">
                                <input
                                  type="checkbox"
                                  checked={isGradeOnly ? true : row.show_grade}
                                  disabled={isReadOnly || saving || isGradeOnly}
                                  onChange={(e) =>
                                    updateSubjectRuleAcrossExams(row.subject_id, {
                                      show_grade: e.target.checked,
                                    })
                                  }
                                  className="h-3.5 w-3.5 rounded"
                                />
                                <span>Show grade of this subject</span>
                              </label>
                              {showOwnScaleDropdown && (
                                <div className="space-y-1">
                                  <div className="text-[10px] font-semibold text-[#475569] dark:text-[#94A3B8]">
                                    Own grade table of this subject (used in all exams) {isGradeOnly ? '(required)' : '(optional)'}
                                  </div>
                                  <select
                                    value={row.grade_scale_id ?? ''}
                                    disabled={isReadOnly || saving}
                                    onChange={(e) => {
                                      if (!window.confirm('This applies to all exams of this rulebook')) return;
                                      updateSubjectRuleAcrossExams(row.subject_id, {
                                        grade_scale_id: e.target.value ? Number(e.target.value) : null,
                                      });
                                    }}
                                    className="w-full h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#0F172A] text-xs"
                                  >
                                    <option value="">
                                      {isGradeOnly ? 'Select scale...' : 'Same as rulebook table'}
                                    </option>
                                    {scales.map((sc) => (
                                      <option key={sc.id} value={sc.id}>
                                        {sc.name} ({sc.basis})
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              )}
                            </td>
                          )}
                          <td className="p-3">
                            <select
                              value={row.template}
                              disabled={isReadOnly || saving}
                              onChange={(e) =>
                                handleChangeRowTemplate(
                                  row.subject_id,
                                  e.target.value as PartTemplateKey
                                )
                              }
                              className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs"
                            >
                              <option value="MAIN">{t('rulebook.template_main')}</option>
                              <option value="ACTIVITY">{t('rulebook.template_activity')}</option>
                              <option value="SINGLE">{t('rulebook.template_single')}</option>
                              <option value="NONE">{t('rulebook.template_none')}</option>
                              {row.template === 'CUSTOM' && (
                                <option value="CUSTOM">Custom parts</option>
                              )}
                            </select>
                          </td>
                          <td className="p-3">
                            {row.template === 'NONE' && row.parts.length === 0 ? (
                              <span className="text-xs italic text-[#64748B] dark:text-[#94A3B8]">
                                {t('rulebook.template_none')}
                              </span>
                            ) : (
                            <div className="flex flex-wrap gap-2">
                              {row.parts.map((p) => (
                                <div
                                  key={p.code}
                                  className="flex items-center gap-1.5 px-2 py-1 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]"
                                >
                                  <span className="text-[11px] font-semibold">
                                    {p.display_label}
                                  </span>
                                  <input
                                    type="number"
                                    min={1}
                                    disabled={isReadOnly || saving}
                                    value={p.max_marks}
                                    onChange={(e) =>
                                      handlePartMaxChange(row.subject_id, p.code, e.target.value)
                                    }
                                    placeholder="Max"
                                    className="w-16 h-7 px-2 rounded border border-[#CBD5E1] dark:border-[#334155] bg-white dark:bg-[#0F172A] text-xs font-bold"
                                  />
                                  {!isReadOnly && (
                                    <button
                                      type="button"
                                      onClick={() => handleRemoveDraftPart(row.subject_id, p.code)}
                                      className="text-red-500 hover:text-red-700"
                                      title="Remove part"
                                    >
                                      <Trash2 className="h-3 w-3" />
                                    </button>
                                  )}
                                </div>
                              ))}
                            </div>
                            )}
                          </td>
                          <td className="p-3 font-extrabold text-sm">
                            {row.template === 'NONE' ? '—' : rowTotal}
                          </td>
                          <td className="p-3">
                            <input
                              type="checkbox"
                              checked={row.template === 'NONE' ? false : row.counts_in_total}
                              disabled={isReadOnly || saving || row.template === 'NONE'}
                              title={
                                row.template === 'NONE'
                                  ? t('rulebook.template_none')
                                  : t('rulebook.counts_in_total')
                              }
                              aria-label={`${row.subject_name} ${t('rulebook.counts_in_total')}`}
                              onChange={(e) =>
                                updateSubjectRuleAcrossExams(row.subject_id, {
                                  counts_in_total: e.target.checked,
                                })
                              }
                              className="h-4 w-4 rounded disabled:opacity-50"
                            />
                          </td>
                          {advancedOptionsOpen && activeExamShowPassFail && (
                            <td className="p-3">
                              <input
                                type="checkbox"
                                checked={row.counts_in_pass}
                                disabled={isReadOnly || saving}
                                title={t('rulebook.counts_in_pass_tooltip')}
                                aria-label={`${row.subject_name} ${t('rulebook.counts_in_pass')}`}
                                onChange={(e) =>
                                  updateSubjectRuleAcrossExams(row.subject_id, {
                                    counts_in_pass: e.target.checked,
                                  })
                                }
                                className="h-4 w-4 rounded"
                              />
                            </td>
                          )}
                          {advancedOptionsOpen && (
                            <td className="p-3 min-w-[140px]">
                              {(() => {
                                const trimmedSlot = row.slot_code.trim();
                                const isCustomMode =
                                  Boolean(customSlotSubjects[row.subject_id]) ||
                                  (trimmedSlot !== '' && trimmedSlot !== 'SECOND_LANG');
                                const selectVal = isCustomMode
                                  ? '__CUSTOM__'
                                  : trimmedSlot === 'SECOND_LANG'
                                  ? 'SECOND_LANG'
                                  : '';
                                return (
                                  <div className="space-y-1">
                                    <select
                                      value={selectVal}
                                      disabled={isReadOnly || saving}
                                      title={t('rulebook.alternate_group_tooltip')}
                                      aria-label={`${row.subject_name} ${t('rulebook.alternate_group')}`}
                                      onChange={(e) => {
                                        const v = e.target.value;
                                        if (v === '__CUSTOM__') {
                                          setCustomSlotSubjects((prev) => ({
                                            ...prev,
                                            [row.subject_id]: true,
                                          }));
                                          if (trimmedSlot === 'SECOND_LANG') {
                                            updateSubjectRuleAcrossExams(row.subject_id, {
                                              slot_code: '',
                                            });
                                          }
                                        } else {
                                          setCustomSlotSubjects((prev) => ({
                                            ...prev,
                                            [row.subject_id]: false,
                                          }));
                                          updateSubjectRuleAcrossExams(row.subject_id, {
                                            slot_code: v,
                                          });
                                        }
                                      }}
                                      className="w-full h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs"
                                    >
                                      <option value="">{t('rulebook.alternate_none')}</option>
                                      <option value="SECOND_LANG">{t('rulebook.alternate_second_lang')}</option>
                                      <option value="__CUSTOM__">{t('rulebook.alternate_custom')}</option>
                                    </select>
                                    {isCustomMode && (
                                      <input
                                        type="text"
                                        maxLength={30}
                                        disabled={isReadOnly || saving}
                                        value={row.slot_code}
                                        placeholder="e.g. OPT_LANG"
                                        onChange={(e) =>
                                          updateSubjectRuleAcrossExams(row.subject_id, {
                                            slot_code: e.target.value.toUpperCase(),
                                          })
                                        }
                                        className="w-full h-7 px-2 rounded border border-[#CBD5E1] dark:border-[#334155] bg-white dark:bg-[#0F172A] text-xs font-mono"
                                      />
                                    )}
                                  </div>
                                );
                              })()}
                            </td>
                          )}
                          {advancedOptionsOpen && activeExamShowPassFail && (
                            <td className="p-3">
                              <input
                                type="number"
                                min={0}
                                disabled={isReadOnly || saving}
                                value={row.pass_marks}
                                placeholder={`${activeScheme.pass_percent}% of total`}
                                title={`${activeScheme.pass_percent}% of total`}
                                onChange={(e) =>
                                  updateSubjectRuleAcrossExams(row.subject_id, {
                                    pass_marks: e.target.value,
                                  })
                                }
                                className="w-28 h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#0F172A] text-xs"
                              />
                            </td>
                          )}
                          <td className="p-3">
                            {!isReadOnly && (
                              <div className="flex flex-wrap items-center gap-1.5">
                                <button
                                  type="button"
                                  disabled={saving || rowIdx === 0}
                                  onClick={() => handleMoveSubjectRow(row.subject_id, 'up')}
                                  title="Move up"
                                  aria-label={`Move ${row.subject_name} up`}
                                  className="h-7 px-2 rounded-lg border text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-40"
                                >
                                  <ArrowUp className="h-3 w-3" />
                                  Up
                                </button>
                                <button
                                  type="button"
                                  disabled={saving || rowIdx === draftRows.length - 1}
                                  onClick={() => handleMoveSubjectRow(row.subject_id, 'down')}
                                  title="Move down"
                                  aria-label={`Move ${row.subject_name} down`}
                                  className="h-7 px-2 rounded-lg border text-xs font-semibold inline-flex items-center gap-1 disabled:opacity-40"
                                >
                                  <ArrowDown className="h-3 w-3" />
                                  Down
                                </button>
                                <button
                                  type="button"
                                  title={t('rulebook.add_part_tooltip')}
                                  onClick={() =>
                                    setNewPartModal({ open: true, subjectId: row.subject_id })
                                  }
                                  className="h-7 px-2.5 rounded-lg border text-xs font-bold inline-flex items-center gap-1 whitespace-nowrap"
                                >
                                  <Plus className="h-3 w-3" />
                                  {t('rulebook.add_part')}
                                </button>
                              </div>
                            )}
                          </td>
                        </tr>
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="flex items-center justify-between rounded-xl bg-[#F8FAFC] dark:bg-[#161D29] border border-[#E2E8F0] dark:border-[#253044] px-4 py-3">
                <span className="text-xs font-bold text-[#475569] dark:text-[#94A3B8]">
                  {t('rulebook.grand_total')}
                </span>
                <span className="text-lg font-extrabold text-[#0F172A] dark:text-[#F8FAFC]">
                  {grandTotalMax}
                </span>
              </div>
            </>
          )}
        </div>
      )}

      {/* STEP 3: FINAL RESULT */}
      {step === 3 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-5">
          <h2 className="font-heading text-base font-bold">{t('rulebook.final_result_title')}</h2>

          <div className="space-y-3">
            {/* Option 1: Semester 2 only */}
            <label
              className={`block rounded-xl border p-4 cursor-pointer transition-colors ${
                finalMode === 'SEMESTER_2_ONLY'
                  ? 'border-[#1769FF] bg-blue-50/50 dark:bg-blue-950/20'
                  : 'border-[#E2E8F0] dark:border-[#253044]'
              }`}
            >
              <div className="flex items-start gap-3">
                <input
                  type="radio"
                  name="finalMode"
                  checked={finalMode === 'SEMESTER_2_ONLY'}
                  disabled={isReadOnly || saving}
                  onChange={() => setFinalMode('SEMESTER_2_ONLY')}
                  className="mt-1"
                />
                <div>
                  <div className="text-sm font-bold">{t('rulebook.final_sem2_only')}</div>
                  <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
                    {t('rulebook.final_sem2_only_desc')}
                  </div>
                </div>
              </div>
            </label>

            {/* Option 2: Average of Sem 1 and Sem 2 */}
            <label
              className={`block rounded-xl border p-4 cursor-pointer transition-colors ${
                finalMode === 'AVERAGE_SEM_1_2'
                  ? 'border-[#1769FF] bg-blue-50/50 dark:bg-blue-950/20'
                  : 'border-[#E2E8F0] dark:border-[#253044]'
              }`}
            >
              <div className="flex items-start gap-3">
                <input
                  type="radio"
                  name="finalMode"
                  checked={finalMode === 'AVERAGE_SEM_1_2'}
                  disabled={isReadOnly || saving}
                  onChange={() => setFinalMode('AVERAGE_SEM_1_2')}
                  className="mt-1"
                />
                <div className="flex-1 space-y-3">
                  <div>
                    <div className="text-sm font-bold">{t('rulebook.final_avg_sem12')}</div>
                    <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
                      {t('rulebook.final_avg_sem12_desc')}
                    </div>
                  </div>

                  {finalMode === 'AVERAGE_SEM_1_2' && (
                    <div className="space-y-3 pt-1">
                      <div>
                        <label className="block text-xs font-bold mb-1">
                          {t('rulebook.missing_policy')}
                        </label>
                        <select
                          value={missingPolicy}
                          disabled={isReadOnly || saving}
                          onChange={(e) => setMissingPolicy(e.target.value as any)}
                          className="w-full md:w-80 h-9 px-3 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#0F172A] text-xs font-semibold"
                        >
                          {MISSING_POLICIES.map((p) => (
                            <option key={p.value} value={p.value}>
                              {p.label}
                            </option>
                          ))}
                        </select>
                      </div>

                      {!annualExamType && !isReadOnly && (
                        <div className="flex items-center gap-3 rounded-lg border border-amber-200 bg-amber-50 dark:bg-amber-950/30 p-3 text-xs">
                          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                          <span>Annual exam type does not exist yet.</span>
                          <button
                            type="button"
                            onClick={handleCreateAnnualExamType}
                            disabled={saving}
                            className="h-8 px-3 rounded-lg bg-[#1769FF] text-white text-xs font-bold"
                          >
                            {t('rulebook.create_annual_exam_type')}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </label>

            {/* Option 3: Other (advanced) */}
            <label
              className={`block rounded-xl border p-4 cursor-pointer transition-colors ${
                finalMode === 'OTHER'
                  ? 'border-[#1769FF] bg-blue-50/50 dark:bg-blue-950/20'
                  : 'border-[#E2E8F0] dark:border-[#253044]'
              }`}
            >
              <div className="flex items-start gap-3">
                <input
                  type="radio"
                  name="finalMode"
                  checked={finalMode === 'OTHER'}
                  disabled={isReadOnly || saving}
                  onChange={() => setFinalMode('OTHER')}
                  className="mt-1"
                />
                <div className="flex-1 space-y-3">
                  <div>
                    <div className="text-sm font-bold">{t('rulebook.final_other')}</div>
                    <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
                      {t('rulebook.final_other_desc')}
                    </div>
                  </div>

                  {finalMode === 'OTHER' && (
                    <div className="space-y-4 pt-2">
                      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                        <div>
                          <label className="block text-xs font-bold mb-1">
                            {t('rulebook.annual_method')}
                          </label>
                          <select
                            value={otherMethod}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setOtherMethod(e.target.value)}
                            className="w-full h-9 px-3 rounded-lg border text-xs"
                          >
                            {DERIVED_METHODS.map((m) => (
                              <option key={m.value} value={m.value}>
                                {m.label}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div>
                          <label className="block text-xs font-bold mb-1">
                            {t('rulebook.rounding_decimals')}
                          </label>
                          <input
                            type="number"
                            min={0}
                            max={2}
                            value={otherRoundDecimals}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setOtherRoundDecimals(Number(e.target.value))}
                            className="w-full h-9 px-3 rounded-lg border text-xs"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-bold mb-1">
                            {t('rulebook.rounding_mode')}
                          </label>
                          <select
                            value={otherRoundMode}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setOtherRoundMode(e.target.value)}
                            className="w-full h-9 px-3 rounded-lg border text-xs"
                          >
                            {ROUNDING_MODES.map((m) => (
                              <option key={m} value={m}>
                                {m}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-bold mb-1">Target exam type</label>
                          <select
                            value={otherFinalExamTypeId}
                            disabled={isReadOnly || saving}
                            onChange={(e) =>
                              setOtherFinalExamTypeId(e.target.value ? Number(e.target.value) : '')
                            }
                            className="w-full h-9 px-3 rounded-lg border text-xs"
                          >
                            <option value="">Annual (auto)</option>
                            {examTypes
                              .filter((et) => !isUnitExam(et))
                              .map((et) => (
                                <option key={et.id} value={et.id}>
                                  {et.name}
                                </option>
                              ))}
                          </select>
                        </div>
                        <div>
                          <label className="block text-xs font-bold mb-1">
                            {t('rulebook.missing_policy')}
                          </label>
                          <select
                            value={missingPolicy}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setMissingPolicy(e.target.value as any)}
                            className="w-full h-9 px-3 rounded-lg border text-xs"
                          >
                            {MISSING_POLICIES.map((p) => (
                              <option key={p.value} value={p.value}>
                                {p.label}
                              </option>
                            ))}
                          </select>
                        </div>
                      </div>

                      {otherMethod === 'BEST_OF_N' && (
                        <div>
                          <label className="block text-xs font-bold mb-1">Best of N</label>
                          <input
                            type="number"
                            min={1}
                            value={otherBestOfN}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setOtherBestOfN(Number(e.target.value))}
                            className="w-32 h-9 px-3 rounded-lg border text-xs"
                          />
                        </div>
                      )}

                      {otherMethod === 'NORMALIZED_AVERAGE' && (
                        <div>
                          <label className="block text-xs font-bold mb-1">Normalize to</label>
                          <input
                            type="number"
                            min={1}
                            value={otherNormalizeTo}
                            disabled={isReadOnly || saving}
                            onChange={(e) => setOtherNormalizeTo(Number(e.target.value))}
                            className="w-32 h-9 px-3 rounded-lg border text-xs"
                          />
                        </div>
                      )}

                      <div className="space-y-2">
                        <div className="text-xs font-bold">{t('rulebook.source_exams')}</div>
                        {directExams
                          .filter((de) => {
                            const et = examTypes.find((x) => x.id === de.exam_type_id);
                            return et ? !isUnitExam(et) : true;
                          })
                          .map((de) => {
                          const src = otherSources.find(
                            (s) => s.source_exam_type_id === de.exam_type_id
                          );
                          return (
                            <div key={de.exam_type_id} className="flex items-center gap-3">
                              <input
                                type="checkbox"
                                checked={Boolean(src)}
                                disabled={isReadOnly || saving}
                                onChange={(e) => {
                                  if (e.target.checked) {
                                    setOtherSources((prev) => [
                                      ...prev,
                                      { source_exam_type_id: de.exam_type_id, weight: 50 },
                                    ]);
                                  } else {
                                    setOtherSources((prev) =>
                                      prev.filter((s) => s.source_exam_type_id !== de.exam_type_id)
                                    );
                                  }
                                }}
                              />
                              <span className="text-xs font-medium w-40">
                                {examNameById.get(de.exam_type_id) || de.exam_type_id}
                              </span>
                              {otherMethod === 'WEIGHTED_PERCENT' && src && (
                                <input
                                  type="number"
                                  value={src.weight}
                                  disabled={isReadOnly || saving}
                                  onChange={(e) =>
                                    setOtherSources((prev) =>
                                      prev.map((s) =>
                                        s.source_exam_type_id === de.exam_type_id
                                          ? { ...s, weight: Number(e.target.value) }
                                          : s
                                      )
                                    )
                                  }
                                  className="w-24 h-8 px-2 rounded border text-xs"
                                />
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            </label>
          </div>

          {!isReadOnly && (
            <div className="flex items-center justify-between pt-2">
              <div className="text-xs text-[#475569] dark:text-[#94A3B8]">
                {(() => {
                  const fe = activeScheme.exams.find((e) => e.is_final);
                  return fe
                    ? `Current final exam: ${examNameById.get(fe.exam_type_id) || fe.exam_type_id} (${fe.kind}${fe.method ? ` • ${fe.method}` : ''})`
                    : 'No final exam saved yet.';
                })()}
              </div>
              <button
                type="button"
                onClick={handleSaveFinalResult}
                disabled={saving}
                className="h-9 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {t('rulebook.save_final_result')}
              </button>
            </div>
          )}
        </div>
      )}

      {/* STEP 4: GRADE TABLE AND PASS RULE */}
      {step === 4 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          <div>
            <h2 className="font-heading text-base font-bold">
              Grade table for this standard
            </h2>
            <p className="text-xs text-[#475569] dark:text-[#94A3B8]">
              Used for all exams (Unit and Semester) unless an exam or a subject has its own table
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div>
              <label className="block text-xs font-bold mb-1">
                Grade table (percent)
              </label>
              <select
                value={activeScheme.overall_scale_id ?? ''}
                disabled={isReadOnly || saving}
                onChange={(e) => e.target.value && handleSelectScale(Number(e.target.value))}
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
              >
                <option value="">Select scale</option>
                {percentScales.map((sc) => (
                  <option key={sc.id} value={sc.id}>
                    {sc.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold mb-1">{t('rulebook.pass_percent')}</label>
              <div className="flex gap-2">
                <input
                  type="number"
                  min={0}
                  max={100}
                  value={passPercentInput}
                  disabled={isReadOnly || saving}
                  onChange={(e) => setPassPercentInput(e.target.value)}
                  onBlur={handleCommitPassPercent}
                  className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
                />
                {!isReadOnly && (
                  <button
                    type="button"
                    onClick={handleCommitPassPercent}
                    disabled={saving}
                    className="h-10 px-3 rounded-xl border text-xs font-bold whitespace-nowrap"
                  >
                    Save
                  </button>
                )}
              </div>
            </div>
            {!isReadOnly && (
              <div className="flex flex-wrap gap-2 items-end">
                {(() => {
                  const missingPresets: { key: string; label: string; run: () => void }[] = [];
                  if (!stdA1ScaleExists) {
                    missingPresets.push({
                      key: 'STD_1_8',
                      label: 'Standard A1 to D scale (Std 1-8)',
                      run: () => handleCreateStdA1ToDScale(),
                    });
                  }
                  if (!std9AEExists) {
                    missingPresets.push({
                      key: 'STD_9_OVERALL_A_E',
                      label: 'Std 9 A to E scale',
                      run: () => handleCreatePresetScale('STD_9_OVERALL_A_E', 'PERCENT', STD_A_E_BANDS, true),
                    });
                  }
                  if (!std910UnitExists) {
                    missingPresets.push({
                      key: 'STD_9_10_UNIT',
                      label: 'Std 9 and 10 unit scale (percent)',
                      run: () => handleCreatePresetScale('STD_9_10_UNIT', 'PERCENT', STD_9_10_UNIT_BANDS, false),
                    });
                  }
                  if (!ws50Exists) {
                    missingPresets.push({
                      key: 'STD_9_WS_50',
                      label: 'W.S. 50 Marks',
                      run: () => handleCreatePresetScale('STD_9_WS_50', 'MARKS', WS_50_BANDS, false),
                    });
                  }
                  if (!rspPe100Exists) {
                    missingPresets.push({
                      key: 'STD_9_RSP_PE_100',
                      label: 'R.S.P/PE 100 Marks',
                      run: () => handleCreatePresetScale('STD_9_RSP_PE_100', 'MARKS', ACTIVITY_100_BANDS, false),
                    });
                  }
                  return missingPresets.length > 0 ? (
                    <div className="flex-1 min-w-[200px]">
                      <label className="block text-xs font-bold mb-1">Add a standard table</label>
                      <select
                        value={selectedPresetScale}
                        disabled={saving}
                        onChange={(e) => {
                          const k = e.target.value;
                          setSelectedPresetScale('');
                          const found = missingPresets.find((p) => p.key === k);
                          if (found) found.run();
                        }}
                        className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-xs font-semibold"
                      >
                        <option value="">Add a standard table...</option>
                        {missingPresets.map((p) => (
                          <option key={p.key} value={p.key}>
                            {p.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  ) : null;
                })()}

                <button
                  type="button"
                  onClick={() => {
                    setEditingNewScale(true);
                    setScaleDraftName('');
                    setScaleDraftBands(STD_A1_D_BANDS);
                  }}
                  className="h-10 px-4 rounded-xl border text-xs font-bold inline-flex items-center gap-1.5"
                >
                  <Plus className="h-4 w-4" />
                  {t('rulebook.new_scale')}
                </button>
              </div>
            )}
          </div>

          {(passPercentInput.trim() === '' || Number(passPercentInput) <= 0) && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 dark:bg-amber-950/30 p-3 text-xs text-amber-800 dark:text-amber-300 flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>
                Pass percentage is 0 or empty. Subjects without their own pass marks use this value, so students would never fail those subjects.
              </span>
            </div>
          )}

          {bandWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 space-y-1">
              {bandWarnings.map((w, i) => (
                <div key={i}>{w}</div>
              ))}
            </div>
          )}

          <div className="space-y-3 border-t border-[#E2E8F0] dark:border-[#253044] pt-4">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <input
                type="text"
                value={scaleDraftName}
                disabled={isReadOnly}
                onChange={(e) => setScaleDraftName(e.target.value)}
                placeholder="Scale name"
                className="h-9 px-3 rounded-lg border border-[#E2E8F0] dark:border-[#253044] text-sm"
              />
              <select
                value={scaleDraftBasis}
                disabled={isReadOnly}
                onChange={(e) => setScaleDraftBasis(e.target.value as 'PERCENT' | 'MARKS')}
                className="h-9 px-3 rounded-lg border border-[#E2E8F0] dark:border-[#253044] text-sm"
              >
                <option value="PERCENT">Percent</option>
                <option value="MARKS">Marks</option>
              </select>
            </div>

            {scaleDraftBands.map((b, idx) => (
              <div key={idx} className="grid grid-cols-5 gap-2 items-center">
                <input
                  type="text"
                  value={b.grade}
                  disabled={isReadOnly}
                  onChange={(e) => {
                    const next = [...scaleDraftBands];
                    next[idx] = { ...b, grade: e.target.value };
                    setScaleDraftBands(next);
                  }}
                  placeholder="Grade"
                  className="h-8 px-2 rounded border text-xs"
                />
                <input
                  type="number"
                  value={b.min_value}
                  disabled={isReadOnly}
                  onChange={(e) => {
                    const next = [...scaleDraftBands];
                    next[idx] = { ...b, min_value: Number(e.target.value) };
                    setScaleDraftBands(next);
                  }}
                  placeholder="Min"
                  className="h-8 px-2 rounded border text-xs"
                />
                <input
                  type="text"
                  value={b.remark || ''}
                  disabled={isReadOnly}
                  onChange={(e) => {
                    const next = [...scaleDraftBands];
                    next[idx] = { ...b, remark: e.target.value };
                    setScaleDraftBands(next);
                  }}
                  placeholder="Remark"
                  className="h-8 px-2 rounded border text-xs col-span-2"
                />
                <div className="flex items-center gap-2">
                  <label
                    title={t('rulebook.band_is_fail_tooltip')}
                    className="text-xs flex items-center gap-1.5 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={b.is_fail}
                      disabled={isReadOnly}
                      title={t('rulebook.band_is_fail_tooltip')}
                      onChange={(e) => {
                        const next = [...scaleDraftBands];
                        next[idx] = { ...b, is_fail: e.target.checked };
                        setScaleDraftBands(next);
                      }}
                    />
                    <span>{t('rulebook.band_is_fail')}</span>
                  </label>
                  {!isReadOnly && (
                    <button
                      type="button"
                      onClick={() =>
                        setScaleDraftBands(scaleDraftBands.filter((_, i) => i !== idx))
                      }
                      className="text-red-500"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))}

            {!isReadOnly && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() =>
                    setScaleDraftBands([
                      ...scaleDraftBands,
                      {
                        grade: '',
                        min_value: 0,
                        remark: '',
                        is_fail: false,
                        sort_order: scaleDraftBands.length + 1,
                      },
                    ])
                  }
                  className="h-8 px-3 rounded-lg border text-xs font-bold"
                >
                  Add band
                </button>
                <button
                  type="button"
                  onClick={handleSaveScale}
                  disabled={saving}
                  className="h-8 px-3 rounded-lg bg-[#1769FF] text-white text-xs font-bold inline-flex items-center gap-1"
                >
                  <Save className="h-3.5 w-3.5" />
                  {t('rulebook.save_scale')}
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* STEP 5: CHECK & ACTIVATE */}
      {step === 5 && (
        <div className="space-y-5">
          {/* Plain-language Summary */}
          <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-heading text-base font-bold">Summary</h2>
              <span className="text-xs text-[#475569] dark:text-[#94A3B8]">
                {(() => {
                  const fe = activeScheme.exams.find((e) => e.is_final);
                  if (!fe) return 'Final result rule: Not selected';
                  const fname = examNameById.get(fe.exam_type_id) || `Exam ${fe.exam_type_id}`;
                  return fe.kind === 'DERIVED'
                    ? `Final result rule: ${fname} (${fe.method || 'Calculated'})`
                    : `Final result rule: ${fname} only`;
                })()}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {activeScheme.exams.map((ex) => {
                const summary = buildExamSummary(
                  activeScheme,
                  ex,
                  scales,
                  examNameById,
                  subjectNameById,
                );

                if (summary.isDerived) {
                  return (
                    <div
                      key={summary.examTypeId}
                      className="rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] p-4 space-y-2 text-xs"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-sm">{summary.examName}</span>
                        <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700 font-bold">
                          {summary.isFinal ? 'Final result' : 'Calculated'}
                        </span>
                      </div>
                      <div className="text-[#475569] dark:text-[#94A3B8]">
                        Method: <span className="font-semibold text-[#0F172A] dark:text-[#F8FAFC]">{summary.method}</span>{' '}
                        {summary.sourceNames.length > 0 ? `from ${summary.sourceNames.join(' + ')}` : ''}
                      </div>
                      <div>{summary.overallGradeLine}</div>
                      {summary.ownGradeTablesLine && (
                        <div className="text-[#475569] dark:text-[#94A3B8]">{summary.ownGradeTablesLine}</div>
                      )}
                      {summary.subjectGradesLine && (
                        <div className="text-[#475569] dark:text-[#94A3B8]">{summary.subjectGradesLine}</div>
                      )}
                      <div>{summary.passFailLine}</div>
                    </div>
                  );
                }

                return (
                  <div
                    key={summary.examTypeId}
                    className="rounded-xl border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] p-4 space-y-2 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-bold text-sm">{summary.examName}</span>
                      <span className="font-bold text-[#1769FF]">
                        Grand total: {summary.grandMax} ({summary.rankBasis === 'TOTAL' ? 'Total' : 'Percent'} basis)
                      </span>
                    </div>
                    <div className="text-[#475569] dark:text-[#94A3B8]">
                      Subjects: {summary.itemLines.length > 0 ? summary.itemLines.join(', ') : 'No parts configured'}
                    </div>
                    <div>{summary.overallGradeLine}</div>
                    {summary.ownGradeTablesLine && (
                      <div className="text-[#475569] dark:text-[#94A3B8]">{summary.ownGradeTablesLine}</div>
                    )}
                    {summary.subjectGradesLine && (
                      <div className="text-[#475569] dark:text-[#94A3B8]">{summary.subjectGradesLine}</div>
                    )}
                    {summary.groupTotalsNote && (
                      <div className="text-[#475569] dark:text-[#94A3B8]">{summary.groupTotalsNote}</div>
                    )}
                    <div>{summary.passFailLine}</div>
                    {ex.show_pass_fail !== false && (
                      <div className="text-[#475569] dark:text-[#94A3B8]">
                        Can fail student: {summary.passRules.length > 0 ? summary.passRules.join(', ') : 'None'}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          {/* Validation & Activate */}
          <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-heading text-base font-bold flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-[#1769FF]" />
                {t('rulebook.validate')}
              </h2>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={handleValidate}
                  disabled={saving}
                  className="h-9 px-4 rounded-xl border text-xs font-bold"
                >
                  {t('rulebook.validate')}
                </button>
                {!isReadOnly && (
                  <button
                    type="button"
                    onClick={handleActivate}
                    disabled={saving || !validation || !validation.valid}
                    className="h-9 px-4 rounded-xl bg-emerald-600 text-white text-xs font-bold disabled:opacity-50"
                  >
                    {t('rulebook.activate')}
                  </button>
                )}
              </div>
            </div>

            {validation && (
              <div className="space-y-2 text-xs">
                {validation.errors.map((e, i) => (
                  <div
                    key={i}
                    className="p-2.5 rounded-lg bg-red-50 dark:bg-red-950/30 border border-red-200 text-red-700 dark:text-red-300 flex items-center gap-2"
                  >
                    <AlertCircle className="h-4 w-4 shrink-0" />
                    {e}
                  </div>
                ))}
                {validation.warnings.map((w, i) => (
                  <div
                    key={i}
                    className="p-2.5 rounded-lg bg-amber-50 dark:bg-amber-950/30 border border-amber-200 text-amber-800 dark:text-amber-300 flex items-center gap-2"
                  >
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    {w}
                  </div>
                ))}
                {validation.valid && validation.warnings.length === 0 && (
                  <div className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700 flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                    Scheme is valid and ready to activate.
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Test Calculator */}
          <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-heading text-base font-bold flex items-center gap-2">
                <SlidersHorizontal className="h-4 w-4 text-[#1769FF]" />
                {t('rulebook.test_calculator')}
              </h2>
              <div className="flex items-center gap-2">
                <select
                  value={testExamId}
                  onChange={(e) => setTestExamId(e.target.value ? Number(e.target.value) : '')}
                  className="h-9 px-3 rounded-xl border text-xs font-semibold"
                >
                  {activeScheme.exams.map((ex) => (
                    <option key={ex.exam_type_id} value={ex.exam_type_id}>
                      {examNameById.get(ex.exam_type_id) || ex.exam_type_id}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={handleRunTestCalculate}
                  disabled={saving || !testExamId}
                  className="h-9 px-4 rounded-xl bg-[#1769FF] text-white text-xs font-bold inline-flex items-center gap-1"
                >
                  <Play className="h-3.5 w-3.5" />
                  {t('rulebook.run_test_calc')}
                </button>
              </div>
            </div>

            <div className="space-y-3">
              {directExams.map((ex) => (
                <div key={ex.exam_type_id} className="border rounded-xl p-3 space-y-2">
                  <div className="text-xs font-bold">
                    {examNameById.get(ex.exam_type_id) || ex.exam_type_id}
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {activeScheme.subjects.map((ss) => {
                      const comps = ex.components.filter((c) => c.subject_id === ss.subject_id);
                      if (comps.length === 0) return null;
                      return (
                        <div key={ss.subject_id} className="flex flex-wrap items-center gap-2 text-xs">
                          <span className="font-semibold w-28 truncate">
                            {subjectNameById.get(ss.subject_id) || ss.subject_id}
                          </span>
                          {comps.map((c) => {
                            const cur = testMarks[ex.exam_type_id]?.[ss.subject_id]?.[c.code] || {
                              marks_obtained: '',
                              mark_status: 'ENTERED',
                            };
                            return (
                              <input
                                key={c.code}
                                type="number"
                                placeholder={`${c.code} /${c.max_marks}`}
                                value={cur.marks_obtained}
                                onChange={(e) =>
                                  setTestMarks((prev) => ({
                                    ...prev,
                                    [ex.exam_type_id]: {
                                      ...(prev[ex.exam_type_id] || {}),
                                      [ss.subject_id]: {
                                        ...(prev[ex.exam_type_id]?.[ss.subject_id] || {}),
                                        [c.code]: {
                                          marks_obtained: e.target.value,
                                          mark_status: 'ENTERED',
                                        },
                                      },
                                    },
                                  }))
                                }
                                className="w-24 h-7 px-2 rounded border text-xs"
                              />
                            );
                          })}
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>

            {testOutput && (
              <div className="rounded-xl bg-[#F8FAFC] dark:bg-[#161D29] p-4 text-xs space-y-3">
                <div className="font-bold">
                  Overall: {testOutput.overall.total_obtained ?? '—'} /{' '}
                  {testOutput.overall.total_max} ({testOutput.overall.percentage ?? '—'}%) • Grade:{' '}
                  {testOutput.overall.grade ?? '—'} • Result: {testOutput.overall.result_status}
                </div>
                {Array.isArray(testOutput.groups) && testOutput.groups.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                    {testOutput.groups.map((gr: any) => (
                      <div
                        key={gr.group_id}
                        className="rounded-lg border border-blue-200 dark:border-blue-800/60 bg-blue-50/40 dark:bg-blue-950/20 px-3 py-2 flex items-center justify-between"
                      >
                        <span className="font-bold truncate mr-2">
                          {gr.name_en} (Group)
                        </span>
                        <span>
                          {gr.marks_obtained ?? '—'}/{gr.total_marks} • {gr.grade ?? '—'} •{' '}
                          <span className="font-bold">{gr.status}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
                {Array.isArray(testOutput.subjects) && testOutput.subjects.length > 0 && (
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2">
                    {testOutput.subjects.map((sr: any) => (
                      <div
                        key={sr.subject_id}
                        className="rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] px-3 py-2 flex items-center justify-between"
                      >
                        <span className="font-semibold truncate mr-2">
                          {subjectNameById.get(sr.subject_id) || sr.subject_id}
                        </span>
                        <span>
                          {sr.marks_obtained ?? '—'}/{sr.total_marks} • {sr.grade ?? '—'} •{' '}
                          <span className="font-bold">{sr.status}</span>
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Preview with saved marks */}
          <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="font-heading text-base font-bold flex items-center gap-2">
                <Layers className="h-4 w-4 text-[#1769FF]" />
                {t('rulebook.preview_class')}
              </h2>
              <div className="flex items-center gap-2">
                <select
                  value={previewClassId}
                  onChange={(e) =>
                    setPreviewClassId(e.target.value ? Number(e.target.value) : '')
                  }
                  className="h-9 px-3 rounded-xl border text-xs"
                >
                  <option value="">Select class</option>
                  {standardClasses.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.class_name}-{c.division}
                    </option>
                  ))}
                </select>
                <select
                  value={previewExamId}
                  onChange={(e) => setPreviewExamId(e.target.value ? Number(e.target.value) : '')}
                  className="h-9 px-3 rounded-xl border text-xs"
                >
                  {activeScheme.exams.map((ex) => (
                    <option key={ex.exam_type_id} value={ex.exam_type_id}>
                      {examNameById.get(ex.exam_type_id) || ex.exam_type_id}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={handleRunPreview}
                  disabled={saving || !previewClassId || !previewExamId}
                  className="h-9 px-4 rounded-xl border text-xs font-bold disabled:opacity-50"
                >
                  {t('rulebook.run_preview')}
                </button>
              </div>
            </div>

            {previewData && (
              <div className="overflow-x-auto border rounded-xl">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b bg-[#F8FAFC] dark:bg-[#161D29]">
                      <th className="p-2">Roll</th>
                      <th className="p-2">Name</th>
                      <th className="p-2">Total</th>
                      <th className="p-2">%</th>
                      <th className="p-2">Grade</th>
                      <th className="p-2">Result</th>
                      <th className="p-2">Rank</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {previewData.students.map((st: any) => (
                      <tr key={st.student_id}>
                        <td className="p-2 font-bold">{st.roll_no}</td>
                        <td className="p-2">{st.name}</td>
                        <td className="p-2">
                          {st.total_obtained ?? '—'} / {st.total_max}
                        </td>
                        <td className="p-2">{st.percentage ?? '—'}%</td>
                        <td className="p-2 font-bold">{st.grade ?? '—'}</td>
                        <td className="p-2 font-bold">{st.result_status}</td>
                        <td className="p-2">{st.rank ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Add Custom Part Modal */}
      {newPartModal.open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#10151F] rounded-2xl border p-6 max-w-sm w-full space-y-4">
            <h3 className="font-heading text-base font-bold">{t('rulebook.add_part')}</h3>
            <input
              type="text"
              placeholder="Code (e.g. PROJECT)"
              value={partForm.code}
              onChange={(e) => setPartForm({ ...partForm, code: e.target.value })}
              className="w-full h-9 px-3 rounded-lg border text-sm"
            />
            <input
              type="text"
              placeholder="Label (e.g. Project)"
              value={partForm.display_label}
              onChange={(e) => setPartForm({ ...partForm, display_label: e.target.value })}
              className="w-full h-9 px-3 rounded-lg border text-sm"
            />
            <input
              type="number"
              placeholder="Max marks"
              value={partForm.max_marks}
              onChange={(e) => setPartForm({ ...partForm, max_marks: e.target.value })}
              className="w-full h-9 px-3 rounded-lg border text-sm"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setNewPartModal({ open: false, subjectId: null })}
                className="h-9 px-4 rounded-lg border text-xs font-bold"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                onClick={handleAddCustomPartSubmit}
                disabled={saving}
                className="h-9 px-4 rounded-lg bg-[#1769FF] text-white text-xs font-bold"
              >
                {t('common.save')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default SubjectMaxMarks;
