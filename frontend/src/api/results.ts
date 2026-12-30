import api from '../api';
export { getApiErrorMessage } from '../utils/apiError';

export interface ExamType {
  id: number;
  name: string;
  weightage: number;
  category?: 'UNIT' | 'SEMESTER' | string;
}

export const isUnitExam = (
  exam: { name?: string | null; category?: string | null } | string
): boolean => {
  const name = typeof exam === 'string' ? exam : exam.name || '';
  const category = typeof exam === 'string' ? undefined : exam.category;
  const norm = name.trim().toLowerCase().replace(/\s+/g, ' ');
  if (
    [
      'unit test',
      'unit test 1',
      'unit test 2',
      'unit test i',
      'unit test ii',
      'ut 1',
      'ut 2',
      'ut1',
      'ut2',
    ].includes(norm) ||
    norm.includes('unit test') ||
    norm.startsWith('ut ')
  ) {
    return true;
  }
  if (
    [
      'semester 1',
      'semester 2',
      'sem 1',
      'sem 2',
      'sem i',
      'sem ii',
      'semester i',
      'semester ii',
      'annual',
      'final',
      'term 1',
      'term 2',
    ].includes(norm) ||
    norm.includes('semester')
  ) {
    return false;
  }
  return (category || '').trim().toUpperCase() === 'UNIT';
};

export interface Subject {
  id: number;
  subject_name: string;
  code: string;
}

export interface ResultSubmit {
  class_id: number;
  subject_id: number;
  exam_type_id: number;
  total_marks?: number;
  marks: { student_id: number; marks_obtained: number }[];
}

export interface ResultResponse {
  id: number;
  student_id: number;
  subject_id: number;
  exam_type_id: number;
  marks_obtained: number;
  total_marks: number;
  percentage: number;
  grade: string;
  status: string;
  submitted_by_id: number;
  approved_by_id: number | null;
}

export interface ResultUpdate {
  marks_obtained: number;
  total_marks?: number;
}

export interface ResultCellGroupDTO {
  group_id: number;
  code: string;
  name_en: string;
  name_mr?: string | null;
  marks_obtained: number | null;
  total_marks: number;
  percentage: number | null;
  grade: string | null;
  status: string | null;
}

export interface StudentResultResponse {
  student_id: number;
  roll_no: string;
  name: string;
  total_obtained: number | null;
  total_max: number;
  percentage: number | null;
  grade: string | null;
  result_status: 'PASS' | 'FAIL' | 'INCOMPLETE';
  rank: number | null;
  subjects: {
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
  }[];
  group_results?: Record<string, ResultCellGroupDTO>;
}

export interface ResultCellPatchPayload {
  student_id: number;
  subject_id: number;
  exam_type_id: number;
  component_code: string;
  marks_obtained: number | null;
  mark_status?: 'ENTERED' | 'ABSENT' | 'EXEMPT' | 'NOT_ENTERED';
  academic_year?: string;
}

export interface ResultCellSubjectDTO {
  student_id: number;
  subject_id: number;
  subject_name: string;
  components: {
    component_code: string;
    marks_obtained: number | null;
    mark_status: string;
  }[];
  marks_obtained: number | null;
  total_marks: number | null;
  percentage: number | null;
  grade: string | null;
  status: string | null;
  result_id: number | null;
  group_result?: ResultCellGroupDTO | null;
}

export const resultApi = {
  patchAdminCell: async (
    payload: ResultCellPatchPayload
  ): Promise<ResultCellSubjectDTO> => {
    const response = await api.patch('/admin/results/cell', payload);
    return response.data;
  },

  patchTeacherCell: async (
    payload: ResultCellPatchPayload
  ): Promise<ResultCellSubjectDTO> => {
    const response = await api.patch('/teacher/results/cell', payload);
    return response.data;
  },

  // Create exam type (admin)
  createExamType: async (
    name: string,
    weightage = 1.0,
    category?: 'UNIT' | 'SEMESTER'
  ): Promise<ExamType> => {
    const response = await api.post('/admin/exam-types/', { name, weightage, category });
    return response.data;
  },

  // Get exam types
  getExamTypes: async (): Promise<ExamType[]> => {
    const response = await api.get('/teacher/exam-types');
    return response.data;
  },
  
  // Get subjects for a class (teacher)
  getSubjectsByClass: async (class_id: number, exam_type_id?: number): Promise<Subject[]> => {
    const params = new URLSearchParams();
    if (exam_type_id) params.append('exam_type_id', exam_type_id.toString());
    const response = await api.get(`/teacher/subjects/by-class/${class_id}?${params.toString()}`);
    return response.data;
  },
  
  // Submit results
  submitResults: async (data: ResultSubmit): Promise<{ message: string }> => {
    const response = await api.post('/teacher/results/submit', data);
    return response.data;
  },
  
  // Get all results (admin)
  getResults: async (class_id?: number, exam_type_id?: number): Promise<ResultResponse[]> => {
    const params = new URLSearchParams();
    if (class_id) params.append('class_id', class_id.toString());
    if (exam_type_id) params.append('exam_type_id', exam_type_id.toString());
    const response = await api.get(`/admin/results?${params.toString()}`);
    return response.data;
  },
  
  // Get results by class and exam (teacher - for loading existing marks)
  getResultsByClassAndExam: async (classId: number, examTypeId: number): Promise<{ students: StudentResultResponse[] }> => {
    try {
      const response = await api.get(`/teacher/results/class/${classId}/exam/${examTypeId}`);
      return response.data;
    } catch {
      return { students: [] };
    }
  },
  
  // Update result (admin auto-save)
  updateResult: async (id: number, data: ResultUpdate): Promise<{ message: string }> => {
    const response = await api.put(`/admin/results/${id}`, data);
    return response.data;
  },
  
  // Approve result (admin)
  approveResult: async (id: number): Promise<{ message: string }> => {
    const response = await api.put(`/admin/results/${id}/approve`);
    return response.data;
  },
  
  // Reject result (admin)
  rejectResult: async (id: number): Promise<{ message: string }> => {
    const response = await api.put(`/admin/results/${id}/reject`);
    return response.data;
  }
};

export interface SubjectExamComponentItem {
  id: number;
  component_code: string;
  display_label: string;
  max_marks: number;
  display_order: number;
}

export interface SubjectWithComponents {
  subject_id: number;
  subject_name: string;
  subject_code: string;
  components: SubjectExamComponentItem[];
}

export interface SubjectExamComponentCreate {
  class_name: string;
  subject_id: number;
  exam_type_id: number;
  component_code: string;
  display_label: string;
  max_marks: number;
  display_order: number;
}

export interface SubjectExamComponentUpdate {
  display_label?: string;
  max_marks?: number;
  display_order?: number;
}

export const subjectExamComponentsApi = {
  listByClass: async (
    class_name: string,
    exam_type_id: number
  ): Promise<SubjectWithComponents[]> => {
    const response = await api.get(
      `/admin/subject-exam-components/by-class/${class_name}/exam/${exam_type_id}`
    );
    return response.data;
  },
  create: async (
    data: SubjectExamComponentCreate
  ): Promise<SubjectExamComponentItem> => {
    const response = await api.post(
      '/admin/subject-exam-components/',
      data
    );
    return response.data;
  },
  update: async (
    id: number,
    data: SubjectExamComponentUpdate
  ): Promise<SubjectExamComponentItem> => {
    const response = await api.put(
      `/admin/subject-exam-components/${id}`,
      data
    );
    return response.data;
  },
  delete: async (id: number): Promise<void> => {
    await api.delete(`/admin/subject-exam-components/${id}`);
  },
  batch: async (
    items: SubjectExamComponentCreate[]
  ): Promise<SubjectExamComponentItem[]> => {
    const response = await api.post(
      '/admin/subject-exam-components/batch',
      { items }
    );
    return response.data;
  },
};

export interface GradeBandDTO {
  id?: number;
  scale_id?: number;
  grade: string;
  min_value: number;
  remark?: string | null;
  grade_point?: number | null;
  is_fail: boolean;
  sort_order: number;
}

export interface GradingScaleDTO {
  id: number;
  name: string;
  basis: 'PERCENT' | 'MARKS';
  bands: GradeBandDTO[];
}

export interface SchemeExamSourceDTO {
  id?: number;
  source_exam_id?: number;
  source_exam_type_id: number;
  weight?: number | null;
}

export interface SchemeComponentDTO {
  id?: number;
  scheme_exam_id?: number;
  subject_id: number;
  code: string;
  display_label: string;
  max_marks: number;
  counted_max?: number | null;
  pass_min?: number | null;
  include_in_total: boolean;
  include_in_pass: boolean;
  is_required: boolean;
  display_order: number;
}

export interface SchemeExamDTO {
  id?: number;
  scheme_id?: number;
  exam_type_id: number;
  kind: 'DIRECT' | 'DERIVED';
  display_order: number;
  method?: string | null;
  normalize_to?: number | null;
  best_of_n?: number | null;
  subject_round_decimals?: number | null;
  subject_round_mode?: string | null;
  is_final?: boolean;
  show_pass_fail?: boolean;
  grade_scale_id?: number | null;
  sources: SchemeExamSourceDTO[];
  components: SchemeComponentDTO[];
}

export interface SchemeSubjectGroupDTO {
  id: number;
  scheme_id: number;
  code: string;
  name_en: string;
  name_mr?: string | null;
  counts_in_total: boolean;
  counts_in_pass: boolean;
  pass_percent?: number | null;
  pass_marks?: number | null;
  display_order: number;
}

export interface SchemeSubjectDTO {
  id?: number;
  scheme_id?: number;
  subject_id: number;
  kind: 'SCORED' | 'GRADE_ONLY';
  slot_code?: string | null;
  counts_in_total: boolean;
  max_marks?: number | null;
  pass_percent?: number | null;
  pass_marks?: number | null;
  counts_in_pass?: boolean;
  show_grade?: boolean;
  grade_scale_id?: number | null;
  group_id?: number | null;
  display_order: number;
}

export interface ResultSchemeSummaryDTO {
  id: number;
  class_name: string;
  academic_year: string;
  version: number;
  name: string | null;
  status: 'DRAFT' | 'ACTIVE' | 'ARCHIVED';
  overall_scale_id: number | null;
  pass_percent: number;
  percent_decimals: number;
  rounding_mode: 'HALF_UP' | 'HALF_EVEN' | 'UP' | 'DOWN';
  rank_scope: 'SECTION' | 'STANDARD';
  rank_basis: 'PERCENT' | 'TOTAL';
  rank_include_failed: boolean;
  missing_source_policy: 'USE_AVAILABLE' | 'TREAT_AS_ZERO' | 'BLOCK';
  change_note: string | null;
  created_at: string;
  activated_at: string | null;
}

export interface ResultSchemeDetailDTO extends ResultSchemeSummaryDTO {
  overall_scale: GradingScaleDTO | null;
  exams: SchemeExamDTO[];
  subjects: SchemeSubjectDTO[];
  groups?: SchemeSubjectGroupDTO[];
}

export interface SubjectCoverageItem {
  subject_id: number;
  subject_name: string;
  divisions: string[];
}

export interface StandardSubjectItem {
  subject_id: number;
  subject_name: string;
  code: string;
  divisions: string[];
}

export interface FinalResultConfigPayload {
  mode: 'SEMESTER_2_ONLY' | 'AVERAGE_SEM_1_2' | 'OTHER';
  missing_source_policy?: 'USE_AVAILABLE' | 'TREAT_AS_ZERO' | 'BLOCK';
  final_exam_type_id?: number | null;
  method?: string | null;
  normalize_to?: number | null;
  best_of_n?: number | null;
  subject_round_decimals?: number | null;
  subject_round_mode?: string | null;
  sources?: SchemeExamSourceDTO[];
}

export interface SchemeValidationDTO {
  valid: boolean;
  errors: string[];
  warnings: string[];
}

export const gradingScalesApi = {
  list: async (): Promise<GradingScaleDTO[]> => {
    const res = await api.get('/admin/grading-scales/');
    return res.data;
  },
  create: async (data: {
    name: string;
    basis: 'PERCENT' | 'MARKS';
    bands: GradeBandDTO[];
  }): Promise<GradingScaleDTO> => {
    const res = await api.post('/admin/grading-scales/', data);
    return res.data;
  },
  update: async (
    id: number,
    data: { name?: string; basis?: 'PERCENT' | 'MARKS'; bands?: GradeBandDTO[] }
  ): Promise<GradingScaleDTO> => {
    const res = await api.put(`/admin/grading-scales/${id}`, data);
    return res.data;
  },
};

export const resultSchemesApi = {
  academicYears: async (): Promise<{ current_year: string; years: string[] }> => {
    const res = await api.get('/admin/result-schemes/academic-years');
    return res.data;
  },
  rollover: async (
    fromYear: string,
    toYear: string
  ): Promise<{
    from_year: string;
    to_year: string;
    created: { class_name: string; source_scheme_id: number; new_scheme_id: number; version: number }[];
    skipped: { class_name: string; source_scheme_id?: number | null; reason: string }[];
  }> => {
    const res = await api.post('/admin/result-schemes/rollover', {
      from_year: fromYear,
      to_year: toYear,
    });
    return res.data;
  },
  standardSubjects: async (className: string): Promise<StandardSubjectItem[]> => {
    const res = await api.get('/admin/result-schemes/standard-subjects', {
      params: { class_name: className },
    });
    return res.data;
  },
  syncSubjects: async (id: number): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/sync-subjects`);
    return res.data;
  },
  setFinalResult: async (
    id: number,
    data: FinalResultConfigPayload
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(`/admin/result-schemes/${id}/final-result`, data);
    return res.data;
  },
  list: async (params?: {
    class_name?: string;
    academic_year?: string;
    status?: string;
  }): Promise<ResultSchemeSummaryDTO[]> => {
    const res = await api.get('/admin/result-schemes/', { params });
    return res.data;
  },
  get: async (id: number): Promise<ResultSchemeDetailDTO> => {
    const res = await api.get(`/admin/result-schemes/${id}`);
    return res.data;
  },
  create: async (data: {
    class_name: string;
    academic_year?: string;
    name?: string;
    overall_scale_id?: number | null;
  }): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post('/admin/result-schemes/', data);
    return res.data;
  },
  quickSetup: async (data: {
    class_name: string;
    academic_year?: string;
  }): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post('/admin/result-schemes/quick-setup', data);
    return res.data;
  },
  update: async (
    id: number,
    data: Partial<ResultSchemeSummaryDTO>
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(`/admin/result-schemes/${id}`, data);
    return res.data;
  },
  copy: async (
    id: number,
    data?: { target_class_name?: string; target_academic_year?: string; name?: string }
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/copy`, data || {});
    return res.data;
  },
  replaceExams: async (
    id: number,
    exams: Omit<SchemeExamDTO, 'id' | 'scheme_id' | 'components'>[]
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(`/admin/result-schemes/${id}/exams`, { exams });
    return res.data;
  },
  replaceSubjects: async (
    id: number,
    subjects: Omit<SchemeSubjectDTO, 'id' | 'scheme_id'>[]
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(`/admin/result-schemes/${id}/subjects`, { subjects });
    return res.data;
  },
  replaceComponents: async (
    id: number,
    components: (Omit<SchemeComponentDTO, 'id' | 'scheme_exam_id'> & { exam_type_id: number })[],
    examTypeId?: number
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(
      `/admin/result-schemes/${id}/components`,
      { components },
      { params: examTypeId !== undefined ? { exam_type_id: examTypeId } : undefined }
    );
    return res.data;
  },
  copyExamComponents: async (
    id: number,
    source_exam_type_id: number,
    target_exam_type_id: number,
    overwrite = false
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/components/copy-exam`, {
      source_exam_type_id,
      target_exam_type_id,
      overwrite,
    });
    return res.data;
  },
  bulkAddComponent: async (
    id: number,
    data: {
      exam_type_ids: number[];
      subject_ids: number[];
      code: string;
      display_label: string;
      max_marks: number;
      include_in_total?: boolean;
      include_in_pass?: boolean;
      is_required?: boolean;
    }
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/components/bulk`, data);
    return res.data;
  },
  subjectCoverage: async (
    id: number
  ): Promise<{ class_name: string; subjects: SubjectCoverageItem[]; warnings: string[] }> => {
    const res = await api.get(`/admin/result-schemes/${id}/subject-coverage`);
    return res.data;
  },
  validate: async (id: number): Promise<SchemeValidationDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/validate`);
    return res.data;
  },
  activate: async (id: number): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/activate`);
    return res.data;
  },
  testCalculate: async (
    id: number,
    data: {
      exam_type_id: number;
      marks: Record<number, Record<number, Record<string, { marks_obtained: number | null; mark_status: string }>>>;
    }
  ) => {
    const res = await api.post(`/admin/result-schemes/${id}/test-calculate`, data);
    return res.data;
  },
  preview: async (id: number, class_id: number, exam_type_id: number) => {
    const res = await api.get(`/admin/result-schemes/${id}/preview`, {
      params: { class_id, exam_type_id },
    });
    return res.data;
  },
  createGroup: async (
    id: number,
    data: {
      code: string;
      name_en: string;
      name_mr?: string | null;
      counts_in_total?: boolean;
      counts_in_pass?: boolean;
      pass_percent?: number | null;
      pass_marks?: number | null;
      display_order?: number;
      member_subject_ids?: number[];
    }
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.post(`/admin/result-schemes/${id}/groups`, data);
    return res.data;
  },
  updateGroup: async (
    id: number,
    groupId: number,
    data: {
      code?: string;
      name_en?: string;
      name_mr?: string | null;
      counts_in_total?: boolean;
      counts_in_pass?: boolean;
      pass_percent?: number | null;
      pass_marks?: number | null;
      display_order?: number;
      member_subject_ids?: number[];
    }
  ): Promise<ResultSchemeDetailDTO> => {
    const res = await api.put(`/admin/result-schemes/${id}/groups/${groupId}`, data);
    return res.data;
  },
  deleteGroup: async (id: number, groupId: number): Promise<ResultSchemeDetailDTO> => {
    const res = await api.delete(`/admin/result-schemes/${id}/groups/${groupId}`);
    return res.data;
  },
  removeSubject: async (id: number, subjectId: number): Promise<ResultSchemeDetailDTO> => {
    const res = await api.delete(`/admin/result-schemes/${id}/subjects/${subjectId}`);
    return res.data;
  },
};
