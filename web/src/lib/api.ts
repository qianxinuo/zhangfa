import type {
  BootstrapData,
  LexiconEntry,
  Project,
  Report,
  ReportSummary,
} from './types';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status = 0) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        'Content-Type': 'application/json',
        ...(init?.headers ?? {}),
      },
    });
  } catch {
    throw new ApiError('无法连接到本地服务，请确认「章法」仍在运行后重试。', 0);
  }
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!response.ok) {
    const message =
      (data && typeof data === 'object' && 'error' in data && typeof (data as { error?: unknown }).error === 'string'
        ? (data as { error: string }).error
        : null) ?? `请求未能完成（HTTP ${response.status}）`;
    throw new ApiError(message, response.status);
  }
  return data as T;
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

export const api = {
  health(): Promise<{ ok: boolean; name: string; version: string }> {
    return request('/api/health');
  },

  bootstrap(): Promise<BootstrapData> {
    return request('/api/bootstrap');
  },

  async saveProject(project: Project): Promise<Project> {
    const data = await request<{ project: Project }>('/api/project', {
      method: 'PUT',
      body: jsonBody(project),
    });
    return data.project;
  },

  async saveLexicon(entries: LexiconEntry[]): Promise<LexiconEntry[]> {
    const data = await request<{ lexicon: LexiconEntry[] }>('/api/lexicon', {
      method: 'PUT',
      body: jsonBody({ entries }),
    });
    return data.lexicon;
  },

  async resetLexicon(): Promise<LexiconEntry[]> {
    const data = await request<{ lexicon: LexiconEntry[] }>('/api/lexicon/reset', {
      method: 'POST',
      body: jsonBody({}),
    });
    return data.lexicon;
  },

  async loadDemo(): Promise<Project> {
    const data = await request<{ project: Project }>('/api/demo', {
      method: 'POST',
      body: jsonBody({}),
    });
    return data.project;
  },

  async check(project: Project): Promise<{ report: Report; project: Project; reports: ReportSummary[] }> {
    return request('/api/check', {
      method: 'POST',
      body: jsonBody({ project }),
    });
  },

  async getReports(): Promise<ReportSummary[]> {
    const data = await request<{ reports: ReportSummary[] }>('/api/reports');
    return data.reports;
  },

  async getReport(id: string): Promise<Report> {
    const data = await request<{ report: Report }>(`/api/reports/${encodeURIComponent(id)}`);
    return data.report;
  },

  async deleteReport(id: string): Promise<ReportSummary[]> {
    const data = await request<{ ok: boolean; reports: ReportSummary[] }>(
      `/api/reports/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    );
    return data.reports;
  },

  /**
   * 批量彻底删除报告。确认弹窗之后的“临时清除”不会调用这里；
   * 只有 8 秒撤销窗口到期、或页面卸载需要立即落盘时才真正提交。
   * `keepalive` 仅用于 pagehide 兜底，让请求在页签关闭/刷新后仍能送达。
   */
  async deleteReports(
    ids: string[],
    options?: { keepalive?: boolean },
  ): Promise<{ deleted: number; deletedIds: string[]; reports: ReportSummary[] }> {
    return request('/api/reports/bulk-delete', {
      method: 'POST',
      body: jsonBody({ ids }),
      keepalive: options?.keepalive === true,
    });
  },

  async exportReport(reportId: string, format: 'md' | 'json'): Promise<{ path: string; filename: string }> {
    return request('/api/export', {
      method: 'POST',
      body: jsonBody({ reportId, format }),
    });
  },

  async openFolder(target: 'exports' | 'data' = 'data'): Promise<{ ok: boolean; path: string }> {
    return request('/api/open-folder', {
      method: 'POST',
      body: jsonBody({ target }),
    });
  },
};
