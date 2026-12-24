import axios from 'axios';

/**
 * Normalize the API base URL so it always ends with `/api/v1` — the prefix the
 * backend mounts every route under. VITE_API_URL is often set to just the host
 * (e.g. "https://host.onrender.com"); this appends the missing suffix so the
 * frontend never calls a path like "/auth/login" that doesn't exist.
 */
export function normalizeApiBaseUrl(url: string): string {
  const base = url.trim().replace(/\/+$/, '');
  return base.endsWith('/api/v1') ? base : `${base}/api/v1`;
}

const api = axios.create({
  baseURL: normalizeApiBaseUrl(import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1'),
  headers: {
    'Content-Type': 'application/json',
  },
});

// Request interceptor: attach JWT token from localStorage
api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers['Authorization'] = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Response interceptor: handle 401 Unauthorized and 403 Forbidden on management APIs
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status;
    if (status === 401) {
      // Clear token and redirect to login
      localStorage.removeItem('access_token');
      localStorage.removeItem('user_data');
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    } else if (status === 403) {
      const url: string = error.config?.url || '';
      if (url.includes('/admin/')) {
        const detail = error.response?.data?.detail;
        window.dispatchEvent(
          new CustomEvent('auth:forbidden', {
            detail: typeof detail === 'string' ? detail : 'Access denied',
          })
        );
      }
    }
    return Promise.reject(error);
  }
);

export default api;
