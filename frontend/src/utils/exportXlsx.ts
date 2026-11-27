export async function downloadLeadsXlsx(params: Record<string, string | number | undefined>, fallbackFilename: string): Promise<void> {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== '') {
      qs.append(k, String(v));
    }
  });
  const queryStr = qs.toString();
  const url = `http://127.0.0.1:8000/api/leads/export-xlsx${queryStr ? `?${queryStr}` : ''}`;

  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`Falha ao exportar XLSX (HTTP ${res.status})`);
  }

  const disp = res.headers.get('Content-Disposition') || '';
  const match = disp.match(/filename="([^"]+)"/i);
  const filename = match ? match[1] : fallbackFilename;

  const blob = await res.blob();
  const objectUrl = window.URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(objectUrl);
}
