import type {
  BootstrapData,
  LexiconEntry,
  Project,
  Report,
  ReportSummary,
} from './types';

export class ApiError extends Error {
  status: number;
  code?: string;
  revision?: number;
  constructor(message: string, status = 0, details?: { code?: string; revision?: number }) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = details?.code;
    this.revision = details?.revision;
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
    const shape =
      data && typeof data === 'object' ? (data as { error?: unknown; code?: unknown; revision?: unknown }) : null;
    const message =
      (shape && typeof shape.error === 'string' ? shape.error : null) ??
      `请求未能完成（HTTP ${response.status}）`;
    throw new ApiError(message, response.status, {
      code: shape && typeof shape.code === 'string' ? shape.code : undefined,
      revision: shape && typeof shape.revision === 'number' ? shape.revision : undefined,
    });
  }
  return data as T;
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

/** 所有写请求都必须携带读取时的 revision，防止覆盖其他窗口/标签页的已确认修改。 */
function ifMatch(revision: number): Record<string, string> {
  return { 'If-Match': `"${revision}"` };
}

export interface Revisioned {
  revision: number;
}

export const api = {
  health(): Promise<{ ok: boolean; name: string; version: string }> {
    return request('/api/health');
  },

  bootstrap(): Promise<BootstrapData> {
    return request('/api/bootstrap');
  },

  saveProject(project: Project, revision: number): Promise<{ project: Project } & Revisioned> {
    return request('/api/project', {
      method: 'PUT',
      headers: ifMatch(revision),
      body: jsonBody(project),
    });
  },

  saveLexicon(entries: LexiconEntry[], revision: number): Promise<{ lexicon: LexiconEntry[] } & Revisioned> {
    return request('/api/lexicon', {
      method: 'PUT',
      headers: ifMatch(revision),
      body: jsonBody({ entries }),
    });
  },

  resetLexicon(revision: number): Promise<{ lexicon: LexiconEntry[] } & Revisioned> {
    return request('/api/lexicon/reset', {
      method: 'POST',
      headers: ifMatch(revision),
      body: jsonBody({}),
    });
  },

  loadDemo(revision: number): Promise<{ project: Project } & Revisioned> {
    return request('/api/demo', {
      method: 'POST',
      headers: ifMatch(revision),
      body: jsonBody({}),
    });
  },

  check(
    project: Project,
    revision: number,
  ): Promise<{ report: Report; project: Project; reports: ReportSummary[] } & Revisioned> {
    return request('/api/check', {
      method: 'POST',
      headers: ifMatch(revision),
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

  async deleteReport(id: string, revision: number): Promise<ReportSummary[]> {
    const data = await request<{ ok: boolean; reports: ReportSummary[] } & Revisioned>(
      `/api/reports/${encodeURIComponent(id)}`,
      { method: 'DELETE', headers: ifMatch(revision) },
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
    revision: number,
    options?: { keepalive?: boolean },
  ): Promise<{ deleted: number; deletedIds: string[]; reports: ReportSummary[] } & Revisioned> {
    return request('/api/reports/bulk-delete', {
      method: 'POST',
      headers: ifMatch(revision),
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
