"""
Pagination helpers for Azure APIs.

Azure uses several different pagination patterns:
  - nextLink (ARM)
  - skipToken (Resource Graph, Cost Management)
  - x-ms-continuation (Monitor)

All return async generators so callers can stream results without
holding the full page set in memory.

Notes
-----
- All executor calls use asyncio.get_running_loop() (correct for Python 3.10+)
- Lambda closures inside loops use default-arg binding (req=request) to avoid
  the classic Python late-binding closure bug
- response.data is explicitly checked to be a list before iterating
"""

from __future__ import annotations

import asyncio
from typing import Any, AsyncGenerator, Callable, Optional

from utils.logger import get_logger

log = get_logger(__name__)


async def paginate_next_link(
    fetch_fn: Callable[..., Any],
    *args: Any,
    page_size: int = 1000,
    **kwargs: Any,
) -> AsyncGenerator[Any, None]:
    """
    Generic paginator for ARM-style nextLink pagination.

    ``fetch_fn`` must be an async callable that accepts (skip, top) kwargs
    and returns an object with ``.value`` (list) and ``.next_link`` (str|None).
    """
    skip = 0
    total_yielded = 0
    page_num = 0

    while True:
        page_num += 1
        log.debug("paginate.next_link", page=page_num, skip=skip, page_size=page_size)

        page = await fetch_fn(*args, skip=skip, top=page_size, **kwargs)
        items = getattr(page, "value", []) or []

        for item in items:
            yield item
            total_yielded += 1

        next_link = getattr(page, "next_link", None)
        if not next_link or not items:
            break

        skip += len(items)

    log.debug("paginate.next_link.done", total=total_yielded)


async def paginate_resource_graph(
    client: Any,
    query: str,
    subscriptions: list[str],
    page_size: int = 1000,
) -> AsyncGenerator[dict, None]:
    """
    Paginate Azure Resource Graph queries using skipToken.

    Resource Graph SDK is synchronous — each page call is wrapped in
    run_in_executor so the async event loop stays unblocked.
    """
    from azure.mgmt.resourcegraph.models import QueryRequest, QueryRequestOptions

    skip_token: Optional[str] = None
    total_yielded = 0
    page_num = 0
    loop = asyncio.get_running_loop()   # safe when called from an async context

    while True:
        page_num += 1
        options = QueryRequestOptions(result_format="objectArray", top=page_size)
        if skip_token:
            options.skip_token = skip_token

        request = QueryRequest(
            subscriptions=subscriptions,
            query=query,
            options=options,
        )

        log.debug(
            "paginate.resource_graph",
            page=page_num,
            has_token=bool(skip_token),
            sub_count=len(subscriptions),
        )

        # Use default-arg binding (req=request) to capture the current value of
        # 'request' in the lambda — avoids the Python late-binding closure issue.
        response = await loop.run_in_executor(
            None, lambda req=request: client.resources(req)
        )

        # response.data is typed as 'object' — must verify it's a list
        rows: list[dict] = response.data if isinstance(response.data, list) else []

        log.info(
            "paginate.resource_graph.page_result",
            page=page_num,
            rows_this_page=len(rows),
            total_records=getattr(response, "total_records", "?"),
            count=getattr(response, "count", "?"),
        )

        for row in rows:
            yield row
            total_yielded += 1

        skip_token = getattr(response, "skip_token", None)
        if not skip_token or not rows:
            break

    log.info("paginate.resource_graph.done", total_rows=total_yielded, pages=page_num)


async def paginate_cost_management(
    client: Any,
    scope: str,
    query_body: Any,
    page_size: int = 1000,
) -> AsyncGenerator[list, None]:
    """
    Paginate Cost Management query results using skipToken.
    Yields each page's raw rows (list[list]) for the caller to unpack.
    """
    skip_token: Optional[str] = None
    page_num = 0
    loop = asyncio.get_running_loop()

    while True:
        page_num += 1
        log.debug("paginate.cost_mgmt", page=page_num, scope=scope)

        def _call(body=query_body) -> Any:
            return client.query.usage(scope=scope, parameters=body)

        result = await loop.run_in_executor(None, _call)

        rows: list[list] = getattr(result, "rows", []) or []
        if rows:
            yield rows

        skip_token = getattr(result, "skip_token", None)
        if not skip_token or not rows:
            break

    log.debug("paginate.cost_mgmt.done", pages=page_num)
