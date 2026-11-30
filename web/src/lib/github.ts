import "server-only";

export type Dispatch = { ok: boolean; message: string };

export async function dispatchFetch(mode: "fetch" | "recompute"): Promise<Dispatch> {
  const { GITHUB_TOKEN: token, GITHUB_REPO: repo, GITHUB_BRANCH: branch = "main" } = process.env;
  if (!token || !repo) return { ok: false, message: "GITHUB_TOKEN and GITHUB_REPO are not set (see docs/DEPLOY.md)." };
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo)) return { ok: false, message: "GITHUB_REPO must look like owner/name." };
  try {
    const response = await fetch(`https://api.github.com/repos/${repo}/actions/workflows/fetch.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" },
      body: JSON.stringify({ ref: branch, inputs: { mode } }),
      signal: AbortSignal.timeout(10_000),
    });
    if (response.ok) return { ok: true, message: mode === "fetch" ? "Started. New prices in about 10 minutes." : "Started. Results update in about 2 minutes." };
    if (response.status === 401) return { ok: false, message: "GitHub refused the token (expired?)." };
    if (response.status === 403 || response.status === 404) return { ok: false, message: `GitHub answered ${response.status}: check repo name and that the token has Actions read and write.` };
    return { ok: false, message: `GitHub answered ${response.status}.` };
  } catch {
    return { ok: false, message: "GitHub could not be reached." };
  }
}
