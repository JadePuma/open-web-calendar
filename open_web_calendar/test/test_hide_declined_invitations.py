# SPDX-FileCopyrightText: 2026 Nicco Kunzmann and Open Web Calendar Contributors <https://open-web-calendar.quelltext.eu/>
#
# SPDX-License-Identifier: GPL-2.0-only

"""Invitations the calendar owner declined or never answered are hidden.

Google Calendar keeps declined and deleted invitations in the iCal feed,
with the owner as an ATTENDEE with PARTSTAT=DECLINED, but hides them in
its own interface. Spam invitations then showed up on the website calendar.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest

from open_web_calendar.app import cache_url
from open_web_calendar.conversion_base import get_calendar_owner_emails

GOOGLE_URL = (
    "https://calendar.google.com/calendar/ical/"
    "owner%40example.com/public/basic.ics"
)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (GOOGLE_URL, {"owner@example.com"}),
        (
            "https://www.google.com/calendar/ical/Owner%40Example.com/private-abc/basic.ics",
            {"owner@example.com"},
        ),
        (
            "https://calendar.google.com/calendar/ical/"
            "abc123%40group.calendar.google.com/public/basic.ics",
            {"abc123@group.calendar.google.com"},
        ),
        ("https://example.com/calendar/ical/owner%40example.com/public/basic.ics", set()),
        ("https://example.com/feed.ics", set()),
    ],
)
def test_owner_from_url(url, expected):
    assert get_calendar_owner_emails(url, []) == expected


@pytest.fixture
def events(client, calendar_content):
    """The events of the test calendar, served from a Google-like url."""
    cache_url(GOOGLE_URL, calendar_content["google-declined-invitation"])
    response = client.get(
        f"/calendar.events.json?url={quote(GOOGLE_URL, safe='')}&timezone=UTC&timeshift=0"
        "&from=2026-11-30&to=2026-12-05"
    )
    return {event["uid"]: event for event in response.json}


def test_invitation_declined_by_owner_is_hidden(events):
    assert "declined-spam-invite@google.com" not in events


def test_invitation_not_answered_by_owner_is_hidden(events):
    assert "unanswered-spam-invite@google.com" not in events


def test_invitation_owner_marked_maybe_is_shown(events):
    assert "tentative-invite@google.com" in events


def test_invitation_accepted_by_owner_is_shown(events):
    assert "accepted-invite@google.com" in events


def test_event_declined_by_a_guest_is_shown(events):
    assert "other-guest-declined@google.com" in events


def test_own_event_is_shown(events):
    assert "own-event@google.com" in events


def test_other_feeds_are_not_filtered(client, calendar_content):
    """Without a known owner, nothing is hidden."""
    url = "https://example.com/not-google.ics"
    content = calendar_content["google-declined-invitation"].replace(
        "X-WR-CALNAME:owner@example.com", "X-WR-CALNAME:Classes"
    )
    cache_url(url, content)
    response = client.get(
        f"/calendar.events.json?url={quote(url, safe='')}&timezone=UTC&timeshift=0"
        "&from=2026-11-30&to=2026-12-05"
    )
    uids = {event["uid"] for event in response.json}
    assert "declined-spam-invite@google.com" in uids
