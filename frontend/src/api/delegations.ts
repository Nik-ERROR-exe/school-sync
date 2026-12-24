import api from '../api';

export type ModuleKey =
  | 'TEACHERS'
  | 'STUDENTS'
  | 'CLASSES'
  | 'CLASS_TEACHERS'
  | 'SUBJECTS'
  | 'PROMOTION'
  | 'RULEBOOKS'
  | 'RESULTS_REVIEW'
  | 'TIMETABLE'
  | 'SUBSTITUTE';

export interface DelegationHolderInfo {
  id: number;
  name: string;
  teacher_id: string | null;
  assigned_at: string;
  note: string | null;
}

export interface ModuleDelegation {
  module_key: ModuleKey;
  holder: DelegationHolderInfo | null;
}

export interface DelegationAssignPayload {
  teacher_id: number;
  note?: string;
}

export const delegationsApi = {
  list: async (): Promise<ModuleDelegation[]> => {
    const res = await api.get<ModuleDelegation[]>('/admin/delegations/');
    return res.data;
  },

  assign: async (
    moduleKey: ModuleKey,
    payload: DelegationAssignPayload
  ): Promise<ModuleDelegation> => {
    const res = await api.put<ModuleDelegation>(
      `/admin/delegations/${moduleKey}`,
      payload
    );
    return res.data;
  },

  revoke: async (moduleKey: ModuleKey): Promise<{ message: string; module_key: string }> => {
    const res = await api.delete<{ message: string; module_key: string }>(
      `/admin/delegations/${moduleKey}`
    );
    return res.data;
  },
};
