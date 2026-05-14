---
description: "Use when writing or modifying async Django views, SSE streaming endpoints, or any async ORM calls. Prevents SynchronousOnlyOperation errors and sse-starlette misuse. Most critical: never call ORM synchronously inside async views."
applyTo: "apps/**/views.py"
---

# FlowRadar — Django Async SSE Patterns

> The most common AI error in this codebase is calling ORM synchronously inside async views,
> causing `SynchronousOnlyOperation` at runtime. Follow these patterns exactly.

---

## Rule 1 — SSE via `StreamingHttpResponse` (never `EventSourceResponse`)

Never use `sse-starlette` or `EventSourceResponse` in `apps/`. Django async views stream via
`StreamingHttpResponse`:

```python
from django.http import StreamingHttpResponse
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

class AnalysisStreamView(APIView):
    permission_classes = [IsAuthenticated]

    async def get(self, request):
        ticker = request.query_params.get("ticker", "").upper()

        async def event_generator():
            async for event in service.run_analysis_stream(ticker):
                yield f"event: {event['event']}\ndata: {event['data']}\n\n"

        response = StreamingHttpResponse(
            event_generator(),
            content_type="text/event-stream",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response
```

---

## Rule 2 — `sync_to_async` for all ORM calls

Never call ORM synchronously inside an async view — it raises `SynchronousOnlyOperation`.

```python
from asgiref.sync import sync_to_async

# ✅ Correct
user = await sync_to_async(User.objects.get)(pk=user_id)
run = await sync_to_async(AnalysisRun.objects.create)(ticker=ticker, status="running")

# ❌ Wrong — blocks the event loop
user = User.objects.get(pk=user_id)
run = AnalysisRun.objects.create(ticker=ticker)
```

For queryset evaluation:

```python
# ✅ Correct
get_run = sync_to_async(lambda: AnalysisRun.objects.filter(ticker=ticker).last())
run = await get_run()
```

---

## Rule 3 — JWT auth in async views

Wrap `request.user` access in `sync_to_async` when the view is async:

```python
from asgiref.sync import sync_to_async

get_user = sync_to_async(lambda: request.user)
user = await get_user()

if not user.is_authenticated:
    return Response({"error": "Unauthorized"}, status=401)
```

---

## Rule 4 — SSE event shape

Must match the existing `useSSE.ts` composable on the frontend:

```
event: log\ndata: <message>\n\n
event: done\ndata: <payload>\n\n
event: error\ndata: <message>\n\n
event: integrity\ndata: <message>\n\n
```

In Python:

```python
yield f"event: log\ndata: {message}\n\n"
yield f"event: done\ndata: {json.dumps(payload)}\n\n"
yield f"event: error\ndata: {error_message}\n\n"
```

Do not invent new event names — the frontend only handles these four.
