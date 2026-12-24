import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'react-hot-toast';
import api from '../api';
import type { ModuleKey } from '../api/delegations';
import { sortClasses } from '../utils/classSorter';

export type { ModuleKey };

export interface SubjectTeachingInfo {
  subject_name: string;
  code: string;
}

export interface ClassTeachingInfo {
  class_name: string;
  division: string;
  subjects: SubjectTeachingInfo[];
}

export interface SchoolStats {
  teachers_count: number;
  classes_count: number;
  students_count: number;
}

export interface UserInfo {
  id: number;
  teacher_id: string | null;
  name: string;
  email: string;
  role: 'ADMIN' | 'TEACHER';
  status: 'ACTIVE' | 'INACTIVE' | 'PENDING';
  classes_teaching?: ClassTeachingInfo[] | null;
  stats?: SchoolStats | null;
  delegated_modules?: ModuleKey[];
}

interface AuthContextType {
  user: UserInfo | null;
  delegated_modules: ModuleKey[];
  isAuthenticated: boolean;
  can: (moduleKey: ModuleKey) => boolean;
  login: (idOrEmail: string, password: string, rememberMe: boolean) => Promise<boolean>;
  logout: () => Promise<void>;
  checkAuth: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

let latestUserSnapshot: UserInfo | null = null;

export function getAuthSnapshot(): {
  user: UserInfo | null;
  can: (moduleKey: ModuleKey) => boolean;
} {
  const u = latestUserSnapshot;
  return {
    user: u,
    can: (moduleKey: ModuleKey) =>
      !!u && (u.role === 'ADMIN' || (u.delegated_modules ?? []).includes(moduleKey)),
  };
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const queryClient = useQueryClient();
  const [hasToken, setHasToken] = useState<boolean>(() => !!localStorage.getItem('access_token'));

  const fetchMe = async (): Promise<UserInfo | null> => {
    const token = localStorage.getItem('access_token');
    if (!token) return null;
    try {
      const response = await api.get('/auth/me');
      const data = response.data;
      if (data && Array.isArray(data.classes_teaching)) {
        data.classes_teaching = sortClasses(data.classes_teaching);
      }
      if (data && !Array.isArray(data.delegated_modules)) {
        data.delegated_modules = [];
      }
      return data as UserInfo;
    } catch {
      localStorage.removeItem('access_token');
      localStorage.removeItem('user_data');
      setHasToken(false);
      return null;
    }
  };

  const { data: user = null, isLoading, refetch } = useQuery<UserInfo | null>({
    queryKey: ['auth', 'me'],
    queryFn: fetchMe,
    enabled: hasToken,
    refetchInterval: hasToken ? 60_000 : false,
    refetchOnWindowFocus: true,
    staleTime: 0,
  });

  latestUserSnapshot = hasToken ? user : null;

  const checkAuth = useCallback(async () => {
    const token = localStorage.getItem('access_token');
    if (!token) {
      setHasToken(false);
      latestUserSnapshot = null;
      queryClient.setQueryData(['auth', 'me'], null);
      return;
    }
    setHasToken(true);
    await refetch();
  }, [queryClient, refetch]);

  useEffect(() => {
    const handleForbidden = (e: Event) => {
      const detail = (e as CustomEvent<string>).detail || 'Access denied';
      toast.error(detail, { id: 'delegation-forbidden' });
      void checkAuth();
    };
    window.addEventListener('auth:forbidden', handleForbidden);
    return () => window.removeEventListener('auth:forbidden', handleForbidden);
  }, [checkAuth]);

  const delegated_modules: ModuleKey[] = user?.delegated_modules ?? [];

  const can = useCallback(
    (moduleKey: ModuleKey): boolean => {
      if (!user) return false;
      if (user.role === 'ADMIN') return true;
      return (user.delegated_modules ?? []).includes(moduleKey);
    },
    [user]
  );

  const login = async (idOrEmail: string, password: string, _rememberMe: boolean): Promise<boolean> => {
    try {
      const response = await api.post('/auth/login', { email: idOrEmail, password });
      const data = response.data;

      localStorage.setItem('access_token', data.access_token);
      setHasToken(true);
      await queryClient.invalidateQueries({ queryKey: ['auth', 'me'] });
      await refetch();
      return true;
    } catch (error: any) {
      if (error.response?.data?.detail) {
        throw new Error(error.response.data.detail);
      }
      throw new Error('Login failed. Please try again.');
    }
  };

  const logout = async () => {
    try {
      await api.post('/auth/logout');
    } catch {
      // Ignore errors on logout
    } finally {
      localStorage.removeItem('access_token');
      localStorage.removeItem('user_data');
      setHasToken(false);
      latestUserSnapshot = null;
      queryClient.setQueryData(['auth', 'me'], null);
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user: hasToken ? user : null,
        delegated_modules,
        isAuthenticated: !!(hasToken && user),
        can,
        login,
        logout,
        checkAuth,
      }}
    >
      {!(hasToken && isLoading) && children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
