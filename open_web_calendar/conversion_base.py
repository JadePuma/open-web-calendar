# SPDX-FileCopyrightText: 2024 Nicco Kunzmann and Open Web Calendar Contributors <https://open-web-calendar.quelltext.eu/>
#
# SPDX-License-Identifier: GPL-2.0-only

import io
import re
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor
from threading import RLock
from urllib.parse import unquote, urljoin, urlparse

import requests
from icalendar import Calendar
from lxml import etree


def get_text_from_url(url):
    """Return the text from a url."""
    return requests.get(url, timeout=10).text


# Google Calendar feeds look like
#   https://calendar.google.com/calendar/ical/<calendar id>/public/basic.ics
# For a person's main calendar, the calendar id is their email address.
GOOGLE_ICAL_PATH = re.compile(r"^/calendar/ical/([^/]+)/[^/]+/[^/]+\.ics$")
GOOGLE_HOSTS = {"calendar.google.com", "www.google.com", "google.com"}


def get_calendar_owner_emails(url: str, calendars) -> set[str]:
    """Return the email addresses that own the calendar at this url.

    Google Calendar puts invitations on the invited person's calendar,
    also the ones they declined or deleted. Google hides those in its
    own interface, but they stay in the iCal feed with the owner as an
    ATTENDEE with PARTSTAT=DECLINED. Knowing the owner lets us hide them too.
    """
    owners = set()
    parsed = urlparse(url or "")
    if (parsed.hostname or "").lower() in GOOGLE_HOSTS:
        match = GOOGLE_ICAL_PATH.match(parsed.path)
        if match:
            calendar_id = unquote(match.group(1)).strip().lower()
            if "@" in calendar_id:
                owners.add(calendar_id)
    for calendar in calendars or []:
        name = str(calendar.get("X-WR-CALNAME", "")).strip().lower()
        if "@" in name and " " not in name:
            owners.add(name)
    return owners


def _as_email(address) -> str:
    """Return the email of a CAL-ADDRESS like mailto:a@b.c in lower case."""
    email = str(address).strip().lower()
    if email.startswith("mailto:"):
        email = email[len("mailto:") :]
    return email


# Invitations the owner declined or deleted (DECLINED), or never answered
# (NEEDS-ACTION). Google Calendar hides both: declined ones by default, and
# unanswered ones from unknown senders when "Add invitations to my calendar"
# is set to "Only if the sender is known". Both stay in the iCal feed.
HIDDEN_OWNER_PARTSTATS = {"DECLINED", "NEEDS-ACTION"}


def is_declined_by_owner(event, owners: set[str]) -> bool:
    """Whether the calendar owner declined or has not accepted this invitation.

    Such events are invitations, often spam, that the owner turned down,
    deleted or never answered. Events the owner created, accepted or
    marked as maybe (TENTATIVE) are kept.
    """
    if not owners:
        return False
    attendees = event.get("ATTENDEE", [])
    if not isinstance(attendees, list):
        attendees = [attendees]
    for attendee in attendees:
        params = getattr(attendee, "params", {}) or {}
        partstat = str(params.get("PARTSTAT", "")).upper()
        if partstat in HIDDEN_OWNER_PARTSTATS and _as_email(attendee) in owners:
            return True
    return False


class ConversionStrategy:
    """Base class for conversions."""

    # TODO: add as parameters
    MAXIMUM_THREADS = 100

    def __init__(self, specification, get_text_from_url=get_text_from_url):
        self.specification = specification
        self.lock = RLock()
        self.components = []
        self.calendar_owners = {}  # calendar index -> set of owner emails
        self.get_text_from_url = get_text_from_url
        self.created()

    def created(self):
        """Template method for subclasses."""

    def error(self, ty, err, tb, url):
        tb_s = io.StringIO()
        traceback.print_exception(ty, err, tb, file=tb_s)
        return self.convert_error(err, url, tb_s.getvalue())

    def retrieve_calendars(self):
        """Retrieve the calendars from different sources."""
        urls = self.specification["url"]
        if isinstance(urls, str):
            urls = [urls]
        assert len(urls) <= self.MAXIMUM_THREADS, (
            f"You can only merge {self.MAXIMUM_THREADS} urls."
            " If you like more, open an issue."
        )
        with ThreadPoolExecutor(max_workers=self.MAXIMUM_THREADS) as e:
            for _e in e.map(self.retrieve_calendar, enumerate(urls)):
                pass  # no error should pass silently; import this

    def get_calendars_from_url(self, url: str):
        """Return a lis of calendars from a URL."""
        if url.startswith("webcal://"):
            url = url.replace("webcal://", "http://", 1)
        calendar_text = self.get_text_from_url(url)
        try:
            return Calendar.from_ical(calendar_text, multiple=True)
        except ValueError:
            # ValueError: Content line could not be parsed into parts:
            # find the alt link
            # see https://stackoverflow.com/a/11466033/1320237
            htmlparser = etree.HTMLParser()
            tree = etree.XML(calendar_text, htmlparser)
            links = tree.xpath('//link[@rel = "alternate" and @type = "text/calendar"]')
            result = []
            for link in links:
                href = link.get("href")
                new_url = urljoin(url, href)
                calendar_text = self.get_text_from_url(new_url)
                result += Calendar.from_ical(calendar_text, multiple=True)
            if result == []:
                # We did not find any link to any calendar from this source.
                raise
            return result

    def retrieve_calendar(self, index_url):
        """Retrieve a calendar from a url"""
        try:
            index, url = index_url
            calendars = self.get_calendars_from_url(url)
            with self.lock:
                self.calendar_owners[index] = get_calendar_owner_emails(
                    url, calendars
                )
            self.collect_components_from(index, calendars)
        except:
            ty, err, tb = sys.exc_info()
            with self.lock:
                self.components.append(self.error(ty, err, tb, url))

    def is_declined_by_owner(self, calendar_index, event) -> bool:
        """Whether the owner of calendar number calendar_index declined the event."""
        return is_declined_by_owner(
            event, self.calendar_owners.get(calendar_index, set())
        )

    def collect_components_from(self, index, calendars):
        """Collect all the compenents from the calendar."""
        raise NotImplementedError("to be implemented in subclasses")

    def merge(self):
        """Return the flask Response for the merged calendars."""
        raise NotImplementedError("to be implemented in subclasses")


__all__ = [
    "ConversionStrategy",
    "get_calendar_owner_emails",
    "get_text_from_url",
    "is_declined_by_owner",
]
