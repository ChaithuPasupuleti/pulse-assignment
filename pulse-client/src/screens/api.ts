export const BASE_URL = 'https://jets-std-red-king.trycloudflare.com';

export async function api(path: string, method = 'GET', body?: object, token?: string) {
  let lastError = 'Network problem, try again';
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const res = await fetch(BASE_URL + path, {
        method,
        headers: {
          'Content-Type': 'application/json',
          'bypass-tunnel-reminder': 'true',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: body ? JSON.stringify(body) : undefined,
      });
      const text = await res.text();
      let data: any;
      try {
        data = JSON.parse(text);
      } catch {
        lastError = 'Server connection unstable, retrying';
        await new Promise((r) => setTimeout(r, 800));
        continue;
      }
      if (!res.ok) throw new Error(data.detail || 'Something went wrong');
      return data;
    } catch (e: any) {
      if (e.message === 'Network request failed') {
        lastError = 'Network problem, try again';
        await new Promise((r) => setTimeout(r, 800));
        continue;
      }
      throw e;
    }
  }
  throw new Error(lastError);
}