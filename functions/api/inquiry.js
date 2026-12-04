// Backup inquiry log. The forms still post to FormSubmit; the browser sends a
// fire-and-forget copy here so leads survive even if email delivery fails.
// Requires a KV binding named INQUIRIES on the Pages project. Without it the
// endpoint still answers 200 with stored:false and never blocks the form.

const MAX_BODY = 20000;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function json(body, status) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  });
}

export async function onRequestPost(context) {
  const { request, env } = context;
  const type = (request.headers.get('content-type') || '').toLowerCase();
  if (!type.includes('application/json')) return json({ ok: false, error: 'unsupported' }, 415);

  const text = await request.text();
  if (text.length > MAX_BODY) return json({ ok: false, error: 'too_large' }, 413);

  let data;
  try {
    data = JSON.parse(text);
  } catch {
    return json({ ok: false, error: 'bad_json' }, 400);
  }

  const fields = data && typeof data.fields === 'object' && data.fields ? data.fields : {};
  const email = String(fields.email || '').trim();
  if (!EMAIL_RE.test(email)) return json({ ok: false, error: 'invalid_email' }, 400);

  const record = {
    ts: new Date().toISOString(),
    form: String(data.form || '').slice(0, 40),
    page: String(data.page || '').slice(0, 200),
    country: (request.cf && request.cf.country) || '',
    fields: Object.fromEntries(
      Object.entries(fields).map(([k, v]) => [String(k).slice(0, 60), String(v).slice(0, 2000)])
    ),
  };

  let stored = false;
  if (env && env.INQUIRIES && typeof env.INQUIRIES.put === 'function') {
    try {
      await env.INQUIRIES.put(
        `inquiry:${record.ts}:${crypto.randomUUID()}`,
        JSON.stringify(record),
        { metadata: { form: record.form, country: record.country } }
      );
      stored = true;
    } catch {
      stored = false;
    }
  }

  return json({ ok: true, stored });
}

export async function onRequest() {
  return json({ ok: false, error: 'method_not_allowed' }, 405);
}
