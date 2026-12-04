import React, { useEffect, useMemo, useState } from 'react';
import { toast } from 'react-hot-toast';
import { useTranslation } from 'react-i18next';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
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
import {
  ExamType,
  GradeBandDTO,
  GradingScaleDTO,
  ResultSchemeDetailDTO,
  ResultSchemeSummaryDTO,
  SchemeComponentDTO,
  SchemeExamDTO,
  SchemeSubjectDTO,
  SubjectCoverageItem,
  gradingScalesApi,
  resultApi,
  resultSchemesApi,
} from '../../api/results';

interface SubjectItem {
  id: number;
  subject_name: string;
  code: string;
}

interface SchoolClassItem {
  id: number;
  class_name: string;
  division: string;
}

const STANDARDS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10'];
const ACADEMIC_YEARS = ['2025-26', '2026-27', '2027-28'];

const DERIVED_METHODS = [
  { value: 'AVERAGE_MARKS', label: 'Average of marks' },
  { value: 'SUM_MARKS', label: 'Sum of marks' },
  { value: 'WEIGHTED_PERCENT', label: 'Weighted percent' },
  { value: 'BEST_OF_N', label: 'Best of N' },
  { value: 'NORMALIZED_AVERAGE', label: 'Normalized average' },
  { value: 'LATEST', label: 'Latest' },
  { value: 'MAX', label: 'Maximum' },
];

const ROUNDING_MODES = ['HALF_UP', 'HALF_EVEN', 'UP', 'DOWN'] as const;
const MISSING_POLICIES = [
  { value: 'USE_AVAILABLE', label: 'Use available semesters' },
  { value: 'TREAT_AS_ZERO', label: 'Treat missing as zero' },
  { value: 'BLOCK', label: 'Block until all entered' },
] as const;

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

  // Screen 0: Start (Standard + Academic Year + Version list)
  const [selectedStandard, setSelectedStandard] = useState<string>('9');
  const [selectedYear, setSelectedYear] = useState<string>('2026-27');
  const [schemes, setSchemes] = useState<ResultSchemeSummaryDTO[]>([]);
  const [allSchemes, setAllSchemes] = useState<ResultSchemeSummaryDTO[]>([]);
  const [loadingList, setLoadingList] = useState(false);

  // Reference data
  const [examTypes, setExamTypes] = useState<ExamType[]>([]);
  const [allSubjects, setAllSubjects] = useState<SubjectItem[]>([]);
  const [classes, setClasses] = useState<SchoolClassItem[]>([]);
  const [scales, setScales] = useState<GradingScaleDTO[]>([]);

  // Active Wizard Scheme
  const [activeScheme, setActiveScheme] = useState<ResultSchemeDetailDTO | null>(null);
  const [step, setStep] = useState<number>(1);
  const [saving, setSaving] = useState(false);

  // Copy modal state
  const [showCopyModal, setShowCopyModal] = useState(false);
  const [copySourceId, setCopySourceId] = useState<number | ''>('');

  // Step 2: Parts & Subjects state
  const [selectedExamTypeId, setSelectedExamTypeId] = useState<number | ''>('');
  const [coverage, setCoverage] = useState<SubjectCoverageItem[]>([]);
  const [coverageWarnings, setCoverageWarnings] = useState<string[]>([]);
  const [selectedSubjectIds, setSelectedSubjectIds] = useState<Set<number>>(new Set());
  const [newPartModal, setNewPartModal] = useState<{
    open: boolean;
    subjectId: number | null;
    bulk: boolean;
  }>({ open: false, subjectId: null, bulk: false });
  const [partForm, setPartForm] = useState({
    code: '',
    display_label: '',
    max_marks: '20',
  });
  const [copyExamTargetId, setCopyExamTargetId] = useState<number | ''>('');

  // Step 3: Grade scale editor state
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
      const [exRes, subRes, clsRes, scRes, allSchRes] = await Promise.all([
        resultApi.getExamTypes(),
        api.get('/admin/subjects/'),
        api.get('/admin/classes/'),
        gradingScalesApi.list(),
        resultSchemesApi.list(),
      ]);
      setExamTypes(exRes || []);
      setAllSubjects(subRes.data || []);
      setClasses(clsRes.data || []);
      setScales(scRes || []);
      setAllSchemes(allSchRes || []);
    } catch {
      toast.error('Failed to load reference data');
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
    } catch {
      toast.error('Failed to load rulebook versions');
    } finally {
      setLoadingList(false);
    }
  };

  useEffect(() => {
    loadReferenceData();
  }, []);

  useEffect(() => {
    loadSchemesForSelection();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedStandard, selectedYear]);

  const openScheme = async (id: number) => {
    try {
      const detail = await resultSchemesApi.get(id);
      setActiveScheme(detail);
      setStep(1);
      setValidation(null);
      setTestOutput(null);
      setPreviewData(null);

      const firstDirect = detail.exams.find((e) => e.kind === 'DIRECT');
      setSelectedExamTypeId(firstDirect ? firstDirect.exam_type_id : '');
      setTestExamId(detail.exams[0]?.exam_type_id ?? '');
      setPreviewExamId(detail.exams[0]?.exam_type_id ?? '');

      if (detail.overall_scale) {
        setScaleDraftName(detail.overall_scale.name);
        setScaleDraftBasis(detail.overall_scale.basis);
        setScaleDraftBands(detail.overall_scale.bands);
        setEditingNewScale(false);
      }

      const cov = await resultSchemesApi.subjectCoverage(id);
      setCoverage(cov.subjects);
      setCoverageWarnings(cov.warnings);
    } catch {
      toast.error('Failed to open rulebook');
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
      toast.error(err.response?.data?.detail || 'Failed to create rulebook');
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
      toast.error(err.response?.data?.detail || 'Failed to copy rulebook');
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
      toast.error(err.response?.data?.detail || 'Failed to create new version');
    } finally {
      setSaving(false);
    }
  };

  // Step 1: Toggle Exam
  const handleToggleExam = async (examType: ExamType, enabled: boolean, kind: 'DIRECT' | 'DERIVED') => {
    if (!activeScheme || isReadOnly) return;
    const current = activeScheme.exams.filter((e) => e.exam_type_id !== examType.id);
    const nextExams = enabled
      ? [
          ...current,
          {
            exam_type_id: examType.id,
            kind,
            display_order: current.length + 1,
            method: kind === 'DERIVED' ? 'AVERAGE_MARKS' : null,
            normalize_to: null,
            best_of_n: null,
            subject_round_decimals: kind === 'DERIVED' ? 0 : null,
            subject_round_mode: kind === 'DERIVED' ? 'HALF_UP' : null,
            sources: [],
          },
        ]
      : current;

    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        nextExams.map((e, idx) => ({
          exam_type_id: e.exam_type_id,
          kind: e.kind,
          display_order: idx + 1,
          method: e.method ?? null,
          normalize_to: e.normalize_to ?? null,
          best_of_n: e.best_of_n ?? null,
          subject_round_decimals: e.subject_round_decimals ?? null,
          subject_round_mode: e.subject_round_mode ?? null,
          sources: e.sources || [],
        }))
      );
      setActiveScheme(updated);
      const firstDirect = updated.exams.find((e) => e.kind === 'DIRECT');
      if (firstDirect && !selectedExamTypeId) {
        setSelectedExamTypeId(firstDirect.exam_type_id);
      }
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update exams');
    } finally {
      setSaving(false);
    }
  };

  const handleSetExamKind = async (examTypeId: number, kind: 'DIRECT' | 'DERIVED') => {
    if (!activeScheme || isReadOnly) return;
    const nextExams = activeScheme.exams.map((e) =>
      e.exam_type_id === examTypeId
        ? {
            ...e,
            kind,
            method: kind === 'DERIVED' ? e.method || 'AVERAGE_MARKS' : null,
            subject_round_decimals: kind === 'DERIVED' ? e.subject_round_decimals ?? 0 : null,
            subject_round_mode: kind === 'DERIVED' ? e.subject_round_mode || 'HALF_UP' : null,
            sources: kind === 'DERIVED' ? e.sources : [],
          }
        : e
    );
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        nextExams.map((e) => ({
          exam_type_id: e.exam_type_id,
          kind: e.kind,
          display_order: e.display_order,
          method: e.method ?? null,
          normalize_to: e.normalize_to ?? null,
          best_of_n: e.best_of_n ?? null,
          subject_round_decimals: e.subject_round_decimals ?? null,
          subject_round_mode: e.subject_round_mode ?? null,
          sources: e.sources || [],
        }))
      );
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update exam kind');
    } finally {
      setSaving(false);
    }
  };

  // Step 2: Subjects & Parts
  const handleToggleSubjectInScheme = async (subjId: number, included: boolean) => {
    if (!activeScheme || isReadOnly) return;
    const next = included
      ? [
          ...activeScheme.subjects,
          {
            subject_id: subjId,
            kind: 'SCORED' as const,
            counts_in_total: true,
            display_order: activeScheme.subjects.length + 1,
          },
        ]
      : activeScheme.subjects.filter((s) => s.subject_id !== subjId);
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceSubjects(
        activeScheme.id,
        next.map((s, idx) => ({ ...s, display_order: idx + 1 }))
      );
      setActiveScheme(updated);
      const cov = await resultSchemesApi.subjectCoverage(activeScheme.id);
      setCoverage(cov.subjects);
      setCoverageWarnings(cov.warnings);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update subjects');
    } finally {
      setSaving(false);
    }
  };

  const handleUpdateSchemeSubject = async (
    subjId: number,
    patch: Partial<SchemeSubjectDTO>
  ) => {
    if (!activeScheme || isReadOnly) return;
    const next = activeScheme.subjects.map((s) =>
      s.subject_id === subjId ? { ...s, ...patch } : s
    );
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceSubjects(activeScheme.id, next);
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update subject rule');
    } finally {
      setSaving(false);
    }
  };

  const handleAddPartSubmit = async () => {
    if (!activeScheme || isReadOnly || !selectedExamTypeId) return;
    const maxNum = Number(partForm.max_marks);
    if (!partForm.code.trim() || !partForm.display_label.trim() || isNaN(maxNum) || maxNum <= 0) {
      toast.error('Enter valid part code, label, and max marks');
      return;
    }

    setSaving(true);
    try {
      if (newPartModal.bulk) {
        const sids = Array.from(selectedSubjectIds);
        if (sids.length === 0) {
          toast.error('Select at least one subject');
          setSaving(false);
          return;
        }
        const updated = await resultSchemesApi.bulkAddComponent(activeScheme.id, {
          exam_type_ids: [Number(selectedExamTypeId)],
          subject_ids: sids,
          code: partForm.code.trim().toUpperCase(),
          display_label: partForm.display_label.trim(),
          max_marks: maxNum,
        });
        setActiveScheme(updated);
      } else if (newPartModal.subjectId !== null) {
        const updated = await resultSchemesApi.bulkAddComponent(activeScheme.id, {
          exam_type_ids: [Number(selectedExamTypeId)],
          subject_ids: [newPartModal.subjectId],
          code: partForm.code.trim().toUpperCase(),
          display_label: partForm.display_label.trim(),
          max_marks: maxNum,
        });
        setActiveScheme(updated);
      }
      setNewPartModal({ open: false, subjectId: null, bulk: false });
      setPartForm({ code: '', display_label: '', max_marks: '20' });
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to add part');
    } finally {
      setSaving(false);
    }
  };

  const handleDeletePart = async (examTypeId: number, subjectId: number, code: string) => {
    if (!activeScheme || isReadOnly) return;
    const flat: (Omit<SchemeComponentDTO, 'id' | 'scheme_exam_id'> & { exam_type_id: number })[] = [];
    for (const ex of activeScheme.exams) {
      for (const c of ex.components) {
        if (ex.exam_type_id === examTypeId && c.subject_id === subjectId && c.code === code) {
          continue;
        }
        flat.push({
          exam_type_id: ex.exam_type_id,
          subject_id: c.subject_id,
          code: c.code,
          display_label: c.display_label,
          max_marks: c.max_marks,
          counted_max: c.counted_max,
          pass_min: c.pass_min,
          include_in_total: c.include_in_total,
          include_in_pass: c.include_in_pass,
          is_required: c.is_required,
          display_order: c.display_order,
        });
      }
    }
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceComponents(activeScheme.id, flat);
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to remove part');
    } finally {
      setSaving(false);
    }
  };

  const handleCopyExamParts = async () => {
    if (!activeScheme || isReadOnly || !selectedExamTypeId || !copyExamTargetId) return;
    setSaving(true);
    try {
      const updated = await resultSchemesApi.copyExamComponents(
        activeScheme.id,
        Number(selectedExamTypeId),
        Number(copyExamTargetId)
      );
      setActiveScheme(updated);
      toast.success('Copied parts to target exam');
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to copy exam parts');
    } finally {
      setSaving(false);
    }
  };

  // Step 3: Live structural gap check on grade bands (no grade calculation!)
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
      toast.error(err.response?.data?.detail || 'Failed to select scale');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveScale = async () => {
    if (!activeScheme || isReadOnly) return;
    if (!scaleDraftName.trim()) {
      toast.error('Enter a scale name');
      return;
    }
    setSaving(true);
    try {
      let saved: GradingScaleDTO;
      if (editingNewScale || !activeScheme.overall_scale_id) {
        saved = await gradingScalesApi.create({
          name: scaleDraftName.trim(),
          basis: scaleDraftBasis,
          bands: scaleDraftBands,
        });
      } else {
        saved = await gradingScalesApi.update(activeScheme.overall_scale_id, {
          name: scaleDraftName.trim(),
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
      toast.error(err.response?.data?.detail || 'Failed to save grading scale');
    } finally {
      setSaving(false);
    }
  };

  // Step 4: Annual / Derived rule save
  const derivedExam = activeScheme?.exams.find((e) => e.kind === 'DERIVED') || null;
  const directExams = activeScheme?.exams.filter((e) => e.kind === 'DIRECT') || [];

  const handleUpdateDerivedExam = async (patch: Partial<SchemeExamDTO>) => {
    if (!activeScheme || isReadOnly || !derivedExam) return;
    const nextExams = activeScheme.exams.map((e) =>
      e.exam_type_id === derivedExam.exam_type_id ? { ...e, ...patch } : e
    );
    setSaving(true);
    try {
      const updated = await resultSchemesApi.replaceExams(
        activeScheme.id,
        nextExams.map((e) => ({
          exam_type_id: e.exam_type_id,
          kind: e.kind,
          display_order: e.display_order,
          method: e.method ?? null,
          normalize_to: e.normalize_to ?? null,
          best_of_n: e.best_of_n ?? null,
          subject_round_decimals: e.subject_round_decimals ?? null,
          subject_round_mode: e.subject_round_mode ?? null,
          sources: e.sources || [],
        }))
      );
      setActiveScheme(updated);
    } catch (err: any) {
      toast.error(err.response?.data?.detail || 'Failed to update annual rule');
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
    } catch {
      toast.error('Validation request failed');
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
      toast.error(err.response?.data?.detail || 'Test calculation failed');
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
      toast.error(err.response?.data?.detail || 'Preview failed');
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
      const detail = err.response?.data?.detail;
      toast.error(detail?.message || detail || 'Activation failed');
    } finally {
      setSaving(false);
    }
  };

  const standardClasses = useMemo(
    () => classes.filter((c) => c.class_name === (activeScheme?.class_name || selectedStandard)),
    [classes, activeScheme, selectedStandard]
  );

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
                {ACADEMIC_YEARS.map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex flex-wrap gap-2">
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
    { id: 3, label: `3. ${t('rulebook.step_grades')}` },
    { id: 4, label: `4. ${t('rulebook.step_annual')}` },
    { id: 5, label: `5. ${t('rulebook.step_check')}` },
  ];

  const activeDirectExam = activeScheme.exams.find(
    (e) => e.exam_type_id === Number(selectedExamTypeId)
  );
  const examNameById = new Map(examTypes.map((e) => [e.id, e.name]));
  const subjectById = new Map(allSubjects.map((s) => [s.id, s]));
  const coverageBySubjectId = new Map(coverage.map((c) => [c.subject_id, c.divisions]));

  return (
    <div className="space-y-6 animate-hero-enter">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-[#E2E8F0] dark:border-[#253044] pb-4">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => setActiveScheme(null)}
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
            onClick={() => setStep(tab.id)}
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
          <h2 className="font-heading text-base font-bold">{t('rulebook.step_exams')}</h2>
          <div className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
            {examTypes.map((et) => {
              const configured = activeScheme.exams.find((e) => e.exam_type_id === et.id);
              const defaultKind = et.name.toLowerCase().includes('annual') ? 'DERIVED' : 'DIRECT';
              return (
                <div key={et.id} className="py-3 flex items-center justify-between gap-4">
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={Boolean(configured)}
                      disabled={isReadOnly || saving}
                      onChange={(e) => handleToggleExam(et, e.target.checked, defaultKind)}
                      className="h-4 w-4 rounded"
                    />
                    <span className="text-sm font-semibold">{et.name}</span>
                  </label>
                  {configured && (
                    <div className="flex items-center gap-2">
                      <select
                        value={configured.kind}
                        disabled={isReadOnly || saving}
                        onChange={(e) =>
                          handleSetExamKind(et.id, e.target.value as 'DIRECT' | 'DERIVED')
                        }
                        className="h-8 px-2.5 rounded-lg border border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29] text-xs font-semibold"
                      >
                        <option value="DIRECT">{t('rulebook.direct')}</option>
                        <option value="DERIVED">{t('rulebook.calculated')}</option>
                      </select>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* STEP 2: PARTS AND MAX MARKS */}
      {step === 2 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              {directExams.map((ex) => (
                <button
                  key={ex.exam_type_id}
                  type="button"
                  onClick={() => setSelectedExamTypeId(ex.exam_type_id)}
                  className={`px-3 py-1.5 rounded-lg text-xs font-bold border ${
                    Number(selectedExamTypeId) === ex.exam_type_id
                      ? 'bg-blue-50 text-[#1769FF] border-blue-200 dark:bg-blue-950/50 dark:border-blue-800'
                      : 'border-[#E2E8F0] dark:border-[#253044]'
                  }`}
                >
                  {examNameById.get(ex.exam_type_id) || `Exam ${ex.exam_type_id}`}
                </button>
              ))}
            </div>

            {!isReadOnly && selectedExamTypeId && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setNewPartModal({ open: true, subjectId: null, bulk: true })}
                  className="h-8 px-3 rounded-lg bg-[#1769FF] text-white text-xs font-bold inline-flex items-center gap-1"
                >
                  <Plus className="h-3.5 w-3.5" />
                  {t('rulebook.bulk_add_part')}
                </button>
                <div className="flex items-center gap-1">
                  <select
                    value={copyExamTargetId}
                    onChange={(e) =>
                      setCopyExamTargetId(e.target.value ? Number(e.target.value) : '')
                    }
                    className="h-8 px-2 rounded-lg border border-[#E2E8F0] dark:border-[#253044] text-xs"
                  >
                    <option value="">Target exam</option>
                    {directExams
                      .filter((ex) => ex.exam_type_id !== Number(selectedExamTypeId))
                      .map((ex) => (
                        <option key={ex.exam_type_id} value={ex.exam_type_id}>
                          {examNameById.get(ex.exam_type_id) || ex.exam_type_id}
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleCopyExamParts}
                    disabled={!copyExamTargetId || saving}
                    className="h-8 px-3 rounded-lg border text-xs font-bold disabled:opacity-50"
                  >
                    {t('rulebook.copy_to_exam')}
                  </button>
                </div>
              </div>
            )}
          </div>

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

          <div className="overflow-x-auto border border-[#E2E8F0] dark:border-[#253044] rounded-xl">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] dark:border-[#253044] bg-[#F8FAFC] dark:bg-[#161D29]">
                  <th className="p-3 w-8"></th>
                  <th className="p-3 font-bold">Subject</th>
                  <th className="p-3 font-bold">Divisions</th>
                  <th className="p-3 font-bold">Kind</th>
                  <th className="p-3 font-bold">{t('rulebook.counts_in_total')}</th>
                  <th className="p-3 font-bold">Parts</th>
                  <th className="p-3 font-bold">Total</th>
                  <th className="p-3 font-bold">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] dark:divide-[#253044]">
                {allSubjects.map((subj) => {
                  const ss = activeScheme.subjects.find((s) => s.subject_id === subj.id);
                  const divs = coverageBySubjectId.get(subj.id) || [];
                  const parts =
                    activeDirectExam?.components.filter((c) => c.subject_id === subj.id) || [];
                  const totalMax = parts.reduce(
                    (acc, p) => acc + (p.include_in_total ? Number(p.max_marks) : 0),
                    0
                  );

                  return (
                    <tr key={subj.id}>
                      <td className="p-3">
                        <input
                          type="checkbox"
                          checked={selectedSubjectIds.has(subj.id)}
                          onChange={(e) => {
                            const next = new Set(selectedSubjectIds);
                            if (e.target.checked) next.add(subj.id);
                            else next.delete(subj.id);
                            setSelectedSubjectIds(next);
                          }}
                        />
                      </td>
                      <td className="p-3 font-semibold">
                        <label className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            checked={Boolean(ss)}
                            disabled={isReadOnly || saving}
                            onChange={(e) =>
                              handleToggleSubjectInScheme(subj.id, e.target.checked)
                            }
                          />
                          <span>{subj.subject_name}</span>
                        </label>
                      </td>
                      <td className="p-3">
                        {divs.length > 0 ? (
                          <div className="flex flex-wrap gap-1">
                            {divs.map((d) => (
                              <span
                                key={d}
                                className="px-1.5 py-0.5 rounded bg-slate-100 dark:bg-[#161D29] text-[10px] font-bold"
                              >
                                {d}
                              </span>
                            ))}
                          </div>
                        ) : ss ? (
                          <span className="text-amber-600 text-[11px] font-semibold">
                            {t('rulebook.no_division_warning')}
                          </span>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="p-3">
                        {ss && (
                          <select
                            value={ss.kind}
                            disabled={isReadOnly || saving}
                            onChange={(e) =>
                              handleUpdateSchemeSubject(subj.id, {
                                kind: e.target.value as 'SCORED' | 'GRADE_ONLY',
                              })
                            }
                            className="h-7 px-2 rounded border border-[#E2E8F0] dark:border-[#253044] text-xs"
                          >
                            <option value="SCORED">{t('rulebook.kind_scored')}</option>
                            <option value="GRADE_ONLY">{t('rulebook.kind_grade_only')}</option>
                          </select>
                        )}
                      </td>
                      <td className="p-3">
                        {ss && (
                          <input
                            type="checkbox"
                            checked={ss.counts_in_total}
                            disabled={isReadOnly || saving}
                            onChange={(e) =>
                              handleUpdateSchemeSubject(subj.id, {
                                counts_in_total: e.target.checked,
                              })
                            }
                          />
                        )}
                      </td>
                      <td className="p-3">
                        <div className="flex flex-wrap gap-1.5">
                          {parts.map((p) => (
                            <span
                              key={p.code}
                              className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/40 border border-blue-200 dark:border-blue-800 text-[11px] font-semibold"
                            >
                              {p.code}: {p.display_label} ({p.max_marks})
                              {!isReadOnly && (
                                <button
                                  type="button"
                                  onClick={() =>
                                    handleDeletePart(Number(selectedExamTypeId), subj.id, p.code)
                                  }
                                  className="text-red-500 hover:text-red-700 ml-1"
                                >
                                  <Trash2 className="h-3 w-3" />
                                </button>
                              )}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="p-3 font-bold">{parts.length > 0 ? totalMax : '—'}</td>
                      <td className="p-3">
                        {!isReadOnly && ss && selectedExamTypeId && (
                          <button
                            type="button"
                            onClick={() =>
                              setNewPartModal({ open: true, subjectId: subj.id, bulk: false })
                            }
                            className="h-7 px-2.5 rounded-lg border text-xs font-bold inline-flex items-center gap-1"
                          >
                            <Plus className="h-3 w-3" />
                            {t('rulebook.add_part')}
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* STEP 3: GRADE TABLE */}
      {step === 3 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div>
              <label className="block text-xs font-bold mb-1">{t('rulebook.scale_select')}</label>
              <select
                value={activeScheme.overall_scale_id ?? ''}
                disabled={isReadOnly || saving}
                onChange={(e) => e.target.value && handleSelectScale(Number(e.target.value))}
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
              >
                <option value="">Select scale</option>
                {scales.map((sc) => (
                  <option key={sc.id} value={sc.id}>
                    {sc.name} ({sc.basis})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-bold mb-1">{t('rulebook.pass_percent')}</label>
              <input
                type="number"
                value={activeScheme.pass_percent}
                disabled={isReadOnly || saving}
                onChange={(e) =>
                  resultSchemesApi
                    .update(activeScheme.id, { pass_percent: Number(e.target.value) })
                    .then(setActiveScheme)
                }
                className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
              />
            </div>
            {!isReadOnly && (
              <button
                type="button"
                onClick={() => {
                  setEditingNewScale(true);
                  setScaleDraftName('');
                  setScaleDraftBands([
                    { grade: 'A', min_value: 75, remark: 'Excellent', is_fail: false, sort_order: 1 },
                    { grade: 'D', min_value: 35, remark: 'Pass', is_fail: false, sort_order: 2 },
                    { grade: 'E', min_value: 0, remark: 'Unsatisfactory', is_fail: true, sort_order: 3 },
                  ]);
                }}
                className="h-10 px-4 rounded-xl border text-xs font-bold inline-flex items-center gap-1.5"
              >
                <Plus className="h-4 w-4" />
                {t('rulebook.new_scale')}
              </button>
            )}
          </div>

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
                  <label className="text-xs flex items-center gap-1">
                    <input
                      type="checkbox"
                      checked={b.is_fail}
                      disabled={isReadOnly}
                      onChange={(e) => {
                        const next = [...scaleDraftBands];
                        next[idx] = { ...b, is_fail: e.target.checked };
                        setScaleDraftBands(next);
                      }}
                    />
                    Fail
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

      {/* STEP 4: ANNUAL RULE */}
      {step === 4 && (
        <div className="rounded-2xl border border-[#E2E8F0] dark:border-[#253044] bg-white dark:bg-[#10151F] p-5 space-y-4">
          {!derivedExam ? (
            <div className="text-sm text-[#475569]">
              No calculated exam enabled in Step 1. Enable Annual as Calculated to configure this step.
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div>
                  <label className="block text-xs font-bold mb-1">
                    {t('rulebook.annual_method')}
                  </label>
                  <select
                    value={derivedExam.method || 'AVERAGE_MARKS'}
                    disabled={isReadOnly || saving}
                    onChange={(e) => handleUpdateDerivedExam({ method: e.target.value })}
                    className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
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
                    value={derivedExam.subject_round_decimals ?? 0}
                    disabled={isReadOnly || saving}
                    onChange={(e) =>
                      handleUpdateDerivedExam({ subject_round_decimals: Number(e.target.value) })
                    }
                    className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold mb-1">
                    {t('rulebook.rounding_mode')}
                  </label>
                  <select
                    value={derivedExam.subject_round_mode || 'HALF_UP'}
                    disabled={isReadOnly || saving}
                    onChange={(e) =>
                      handleUpdateDerivedExam({ subject_round_mode: e.target.value })
                    }
                    className="w-full h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
                  >
                    {ROUNDING_MODES.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-xs font-bold mb-1">
                  {t('rulebook.missing_policy')}
                </label>
                <select
                  value={activeScheme.missing_source_policy}
                  disabled={isReadOnly || saving}
                  onChange={(e) =>
                    resultSchemesApi
                      .update(activeScheme.id, {
                        missing_source_policy: e.target.value as any,
                      })
                      .then(setActiveScheme)
                  }
                  className="w-full md:w-80 h-10 px-3 rounded-xl border border-[#E2E8F0] dark:border-[#253044] text-sm"
                >
                  {MISSING_POLICIES.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="space-y-2">
                <div className="text-xs font-bold">{t('rulebook.source_exams')}</div>
                {directExams.map((de) => {
                  const src = derivedExam.sources.find(
                    (s) => s.source_exam_type_id === de.exam_type_id
                  );
                  return (
                    <div key={de.exam_type_id} className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={Boolean(src)}
                        disabled={isReadOnly || saving}
                        onChange={(e) => {
                          const nextSources = e.target.checked
                            ? [
                                ...derivedExam.sources,
                                { source_exam_type_id: de.exam_type_id, weight: 50 },
                              ]
                            : derivedExam.sources.filter(
                                (s) => s.source_exam_type_id !== de.exam_type_id
                              );
                          handleUpdateDerivedExam({ sources: nextSources });
                        }}
                      />
                      <span className="text-sm font-medium w-40">
                        {examNameById.get(de.exam_type_id) || de.exam_type_id}
                      </span>
                      {derivedExam.method === 'WEIGHTED_PERCENT' && src && (
                        <input
                          type="number"
                          value={src.weight ?? 0}
                          disabled={isReadOnly || saving}
                          onChange={(e) => {
                            const nextSources = derivedExam.sources.map((s) =>
                              s.source_exam_type_id === de.exam_type_id
                                ? { ...s, weight: Number(e.target.value) }
                                : s
                            );
                            handleUpdateDerivedExam({ sources: nextSources });
                          }}
                          className="w-24 h-8 px-2 rounded border text-xs"
                        />
                      )}
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      )}

      {/* STEP 5: CHECK & ACTIVATE */}
      {step === 5 && (
        <div className="space-y-5">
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
                            {subjectById.get(ss.subject_id)?.subject_name || ss.subject_id}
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
              <div className="rounded-xl bg-[#F8FAFC] dark:bg-[#161D29] p-4 text-xs space-y-2">
                <div className="font-bold">
                  Overall: {testOutput.overall.total_obtained ?? '—'} /{' '}
                  {testOutput.overall.total_max} ({testOutput.overall.percentage ?? '—'}%) • Grade:{' '}
                  {testOutput.overall.grade ?? '—'} • Result: {testOutput.overall.result_status}
                </div>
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

      {/* Add Part Modal */}
      {newPartModal.open && (
        <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-[#10151F] rounded-2xl border p-6 max-w-sm w-full space-y-4">
            <h3 className="font-heading text-base font-bold">
              {newPartModal.bulk ? t('rulebook.bulk_add_part') : t('rulebook.add_part')}
            </h3>
            <input
              type="text"
              placeholder="Code (e.g. ORAL)"
              value={partForm.code}
              onChange={(e) => setPartForm({ ...partForm, code: e.target.value })}
              className="w-full h-9 px-3 rounded-lg border text-sm"
            />
            <input
              type="text"
              placeholder="Label (e.g. Oral)"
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
                onClick={() => setNewPartModal({ open: false, subjectId: null, bulk: false })}
                className="h-9 px-4 rounded-lg border text-xs font-bold"
              >
                {t('common.cancel')}
              </button>
              <button
                type="button"
                onClick={handleAddPartSubmit}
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
