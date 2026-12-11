let csrf = "";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export function setCsrf(value: string) {
  csrf = value;
}

export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: {
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(csrf ? { "X-CSRF-Token": csrf } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return readResponse<T>(response, path);
}

async function readResponse<T>(response: Response, path: string): Promise<T> {
  if (!response.ok) {
    if (
      response.status === 401 &&
      !["/auth/login", "/auth/me"].includes(path)
    ) {
      window.dispatchEvent(new Event("autoshift:session-expired"));
    }
    const error = await response
      .json()
      .catch(() => ({ detail: "Không kết nối được tới backend." }));
    const detail = Array.isArray(error.detail)
      ? error.detail.map((e: { msg: string }) => e.msg).join("; ")
      : error.detail;
    throw new ApiError(
      String(detail || "Không thực hiện được thao tác."),
      response.status,
    );
  }
  return response.json() as Promise<T>;
}

export async function uploadExcel<T>(path: string, file: File): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/octet-stream",
      "X-CSRF-Token": csrf,
    },
    body: file,
  });
  return readResponse<T>(response, path);
}

export async function downloadExcel(
  month: string,
  view = "latest",
  jobId?: number,
  recordId?: number,
) {
  const query = new URLSearchParams({ view });
  if (jobId) query.set("job_id", String(jobId));
  if (recordId) query.set("record_id", String(recordId));
  const response = await fetch(`/api/months/${month}/export?${query}`, {
    credentials: "same-origin",
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail);
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  const originalName = response.headers
    .get("Content-Disposition")
    ?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  link.download = originalName
    ? decodeURIComponent(originalName)
    : `AutoShift-${month}-${view}.xlsx`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
