"""The public MCP server: `search_jobs`, `get_job` and the rules that the user's assistant follows.

The arguments hold the user's profile, so they are never logged, stored or put in an error message.
"""

import json
import logging
import traceback
from collections.abc import Iterable
from dataclasses import asdict
from datetime import UTC
from typing import Annotated, Any, get_args
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, InputRequiredResult, ToolAnnotations
from pydantic import AfterValidator, Field, ValidationError
from pydantic_core import PydanticCustomError
from starlette.applications import Starlette
from starlette.datastructures import State

from core.models import EmploymentType, SearchProfile, WorkMode
from repositories.jobs import Job, JobsRepo
from services.search import (
    MAX_COMPANY_CHARS,
    MAX_LIST_ITEMS,
    MAX_SEEN_JOB_IDS,
    MAX_SENIORITY_CHARS,
    MAX_SUMMARY_CHARS,
    MAX_TITLE_CHARS,
    InvalidFields,
    MissingFields,
    SearchService,
)

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 256 * 1024

RULES = """\
1. Ask the user for their languages, the countries where they may work, and their country of \
residence. Send them on every search.
2. Send the company blacklist and the IDs of all jobs already shown with every search.
3. Score each candidate's fit from 1 to 10 against the user's profile.
4. Drop every candidate scoring below 7. Never mention dropped jobs.
5. For each job with `remote_check_needed` true, call `get_job`. Drop the job unless the posting \
explicitly says it is open to the user's country of residence.
6. For each job with `country_check_needed` true, call `get_job` and check which country the \
posting puts the job in. If the user may work in that country, show the job as usual. If it is \
another country, drop the job. If you can't tell, show the job and say that its country isn't \
confirmed.
7. Show at most 20 jobs, each with score, title, company, location, a one-line reason and the \
link. Fewer is fine.
8. Tell the user to apply on the employer's page. Pick Ma Job never applies.
9. Never invent facts about a job that aren't in the returned fields."""

INSTRUCTIONS = f"Pick Ma Job searches current job postings. Follow these rules:\n{RULES}"
SEARCH_JOBS = (
    "Find job postings that fit the user. Returns candidates that you must score and filter "
    f"before you show any. Follow these rules:\n{RULES}"
)
GET_JOB = (
    "Get the full stored record of one job, with its description and apply link. "
    f"Follow these rules:\n{RULES}"
)
NEXT_STEP = f"Before you answer the user, follow these rules:\n{RULES}"

UNAVAILABLE = "Search is unavailable right now. Try again later."
JOB_GONE = "This job is no longer available."
CRASHED = "Something went wrong on the server. Try again later."
# The user can't know this ID, so unlike other missing fields it isn't asked for
MISSING_JOB_ID = (
    "Missing fields: job_id. Take it from a `search_jobs` candidate, then call the tool again."
)

_READ_ONLY = ToolAnnotations(read_only_hint=True)


def _not_blank[T: (str, tuple[str, ...])](value: T) -> T:
    """Report a blank value as missing, together with the fields that are absent."""
    values = (value,) if isinstance(value, str) else value
    if not any(item.strip() for item in values):
        raise PydanticCustomError("missing", "Field required")
    return value


class _SafeServer(MCPServer):
    """An MCP server whose tool errors and logs never contain an argument."""

    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        """Call a tool, with null and empty text arguments treated as omitted."""
        given = {key: value for key, value in arguments.items() if value not in (None, "")}
        try:
            return await super().call_tool(name, given, context)
        except ToolError as error:
            safe = _safe_error(name, error)
        # Raised outside the handler, so that it doesn't carry the original either
        raise safe


def _safe_error(name: str, error: ToolError) -> ToolError:
    cause = error.__cause__
    if isinstance(cause, MissingFields):
        return _fields_error(cause.fields, [])
    if isinstance(cause, InvalidFields):
        return _fields_error([], cause.fields)
    if isinstance(error, UnexpectedToolError):
        # Without the exception's text: it may quote an argument
        logger.error(
            "Tool %s crashed with %s\n%s",
            name,
            type(cause).__qualname__,
            "".join(traceback.format_tb(cause.__traceback__ if cause else None)),
        )
        return ToolError(CRASHED)
    if isinstance(cause, ValidationError):
        details = cause.errors(include_url=False, include_context=False, include_input=False)
        # A missing key inside a value makes that value invalid, not missing
        missing = {
            str(item["loc"][0])
            for item in details
            if item["type"] == "missing" and len(item["loc"]) == 1
        }
        if "job_id" in missing:  # the only argument of `get_job`
            return ToolError(MISSING_JOB_ID)
        return _fields_error(missing, {str(item["loc"][0]) for item in details} - missing)
    if isinstance(cause, ToolError):
        return ToolError(str(cause))  # raised by the tool itself; without the SDK's prefix
    return ToolError("Unknown tool.")


def _fields_error(missing: Iterable[str], invalid: Iterable[str]) -> ToolError:
    parts = []
    if names := ", ".join(sorted(missing)):
        parts.append(f"Missing fields: {names}. Ask the user for them, then call the tool again.")
    if names := ", ".join(sorted(invalid)):
        parts.append(
            f"Invalid fields: {names}. Correct them as their descriptions say, "
            "then call the tool again."
        )
    return ToolError(" ".join(parts))


def create_mcp_server(state: State) -> MCPServer:
    """Build the server. Its tools read `search_service` and `jobs_repo` from the app's state.

    Both are read on each call, as the app's lifespan sets them later. `search_service` is None
    if search is unavailable.
    """
    # At DEBUG, the SDK logs malformed request bodies
    logging.getLogger("mcp").setLevel(logging.INFO)
    # Without subscriptions, no client can hold a stream open
    server = _SafeServer(
        "Pick Ma Job", instructions=INSTRUCTIONS, log_level=None, subscriptions=False
    )

    @server.tool(description=SEARCH_JOBS, annotations=_READ_ONLY, structured_output=False)
    async def search_jobs(
        languages: Annotated[
            tuple[str, ...],
            AfterValidator(_not_blank),
            Field(
                description="Languages the user can work in, as ISO 639-1 codes such as `en`. "
                f"Ask the user. At most {MAX_LIST_ITEMS}."
            ),
        ],
        work_rights_countries: Annotated[
            tuple[str, ...],
            AfterValidator(_not_blank),
            Field(
                description="Countries where the user may work, as ISO 3166-1 alpha-2 codes such "
                "as `DE`. List every country of a region such as the EU. Ask the user. "
                f"At most {MAX_LIST_ITEMS}."
            ),
        ],
        residence_country: Annotated[
            str,
            AfterValidator(_not_blank),
            Field(
                description="Country where the user lives, as an ISO 3166-1 alpha-2 code such as "
                "`DE`. Ask the user."
            ),
        ],
        target_titles: Annotated[
            tuple[str, ...],
            Field(
                description=f"Job titles the user looks for. At most {MAX_LIST_ITEMS}, each at "
                f"most {MAX_TITLE_CHARS} characters."
            ),
        ] = (),
        seniority: Annotated[
            str | None,
            Field(
                description="The user's level, such as `junior` or `senior`. "
                f"At most {MAX_SENIORITY_CHARS} characters."
            ),
        ] = None,
        cv_summary: Annotated[
            str | None,
            Field(
                description="Short summary of the user's skills and experience, without name or "
                f"contact details. At most {MAX_SUMMARY_CHARS} characters."
            ),
        ] = None,
        work_modes: Annotated[
            tuple[str, ...],
            Field(description=f"Any of: {', '.join(get_args(WorkMode))}. Empty means any."),
        ] = (),
        preferred_countries: Annotated[
            tuple[str, ...],
            Field(
                description="Only return on-site and hybrid jobs in these countries, or with no "
                "confirmed country. Give ISO 3166-1 alpha-2 codes. Empty means any. "
                f"At most {MAX_LIST_ITEMS}."
            ),
        ] = (),
        employment_types: Annotated[
            tuple[str, ...],
            Field(description=f"Any of: {', '.join(get_args(EmploymentType))}. Empty means any."),
        ] = (),
        blacklist: Annotated[
            tuple[str, ...],
            Field(
                description="Names of companies whose jobs the user never wants to see. Send it "
                f"with every search. At most {MAX_LIST_ITEMS}, each at most {MAX_COMPANY_CHARS} "
                "characters."
            ),
        ] = (),
        seen_job_ids: Annotated[
            tuple[UUID, ...],
            Field(
                description="`job_id` of every job already shown to the user. Send them with "
                f"every search. At most {MAX_SEEN_JOB_IDS}."
            ),
        ] = (),
        limit: Annotated[
            int | None,
            Field(
                description="Most candidates to return, at least 1. The server has a default and "
                "a maximum."
            ),
        ] = None,
    ) -> str:
        service: SearchService | None = state.search_service
        if service is None:
            raise ToolError(UNAVAILABLE)
        candidates = await service.search(
            SearchProfile(
                languages=languages,
                work_rights_countries=work_rights_countries,
                residence_country=residence_country,
                target_titles=target_titles,
                seniority=seniority,
                cv_summary=cv_summary,
                work_modes=work_modes,
                preferred_countries=preferred_countries,
                employment_types=employment_types,
                blacklist=blacklist,
                seen_job_ids=seen_job_ids,
                limit=limit,
            )
        )
        return _json({"candidates": [asdict(job) for job in candidates], "next_step": NEXT_STEP})

    @server.tool(description=GET_JOB, annotations=_READ_ONLY, structured_output=False)
    async def get_job(
        job_id: Annotated[UUID, Field(description="`job_id` of a candidate from `search_jobs`.")],
    ) -> str:
        repo: JobsRepo = state.jobs_repo
        job = await repo.get(job_id)
        return JOB_GONE if job is None else _json(_record(job))

    return server


def create_mcp_app(server: MCPServer) -> Starlette:
    """Build the web app that serves `/mcp`. The host must run `server.session_manager`."""
    return server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        max_request_body_size=MAX_BODY_BYTES,
        # A public server without login has nothing that DNS rebinding could reach
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


def _record(job: Job) -> dict[str, Any]:
    """The fields of a search candidate that are stored, and the ones only this tool returns."""
    return {
        "job_id": job.id,
        "title": job.title,
        "company": job.company_name,
        "location_text": job.location_text,
        "work_mode": job.work_mode,
        "country_codes": job.country_codes,
        "remote_countries": job.remote_countries,
        "remote_check_needed": job.work_mode == "remote" and job.remote_countries is None,
        "country_check_needed": job.work_mode != "remote" and not job.country_codes,
        "employment_type": job.employment_type,
        "posted_date": job.effective_posted_at.astimezone(UTC).date(),
        "language": job.language,
        "url": job.url,
        "apply_url": job.apply_url,
        "description_short": job.description_short,
    }


def _json(value: dict[str, Any]) -> str:
    """Write compact JSON, with IDs and dates as text."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
