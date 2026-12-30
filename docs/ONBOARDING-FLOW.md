# When a client asks for a report: reuse one of ours, or start from their sample?

> **Since then:** both are under **Clients**: a client's page starts from our reports, with "They sent a sample" beside it.

## 1. Pros and cons, written before building anything
Two ways exist in the app today, and they don't know about each other.

**A · Start from our reports** (Guided journeys, "For a client": pick from the inventory)

| Pros | Cons |
|---|---|
| Data connections, checks and layout already work | The client's sample is never looked at: someone compares by eye |
| One change later reaches everyone who gets the report | A client can be talked into a report that misses something they need, and nobody notices until the first deck |
| Ready the same day | Doesn't say what to do when a report is *nearly* right |
| Known cost: nothing new to maintain | Ranks by the client's data, not by what they asked for |

**B · Start from the client's sample** (upload a PowerPoint on step 1)

| Pros | Cons |
|---|---|
| Exactly what they asked for, in their look | Every table and chart has to be connected to data from scratch |
| Nothing is lost by accident | A new report to maintain for one client, even when a standard one would have done |
| No need to know our inventory | The same slide gets rebuilt again and again, slightly differently |
| | The sample holds typed values (possibly someone else's) that must not reach a client deck |

**C · Merge them: the sample says what the client wants, our reports say what we already have**

| Pros | Cons |
|---|---|
| One way in, with or without a sample | The app has to match slides, and will sometimes be wrong: a person must confirm |
| "The standard one covers 7 of 8 slides" is a conversation to have with the client | Matching is only as good as the inventory |
| Only what's really new gets built | One more screen, unless it replaces choices people already make |

First guess: C. The open question is what the user decides, how many times, and what the app can already do.

## 2. The four standard reports used for the test
In the inventory now, generated in code with made-up numbers (`otpl/packs.py`):

| Report | Pages besides cover, contents and disclosures |
|---|---|
| Fixed income investment pack | Summary, credit quality, maturity profile, largest bonds, performance, commentary |
| Equity investment pack | Summary, sectors, countries, top 10 holdings, what helped and hurt, performance, commentary |
| Accounting report | Net assets, income and expenses, transactions, realised gains, fees |
| Sustainability report | Scores, carbon footprint, largest emitters, engagement, exclusions |

A field means the same thing in every report (a test checks it), so a page can be lent without renaming its data.

## 3. Five rounds
Tried on nine made-up client samples, 52 pages with typed values, as a client would send them. We have a page that
says the same thing for 37 of them. The matching was adjusted on the first six samples (33 pages); the last three
(19 pages) were written afterwards and the matching was left alone. `experiments/onboarding/`
now measures the matching as built (below), so it no longer gives the numbers in this table.

| Round | Tried | What happened | What it changed |
|---|---|---|---|
| 1 | **Start from ours**, ranked by the client's data (as today) | The pension fund that wants bonds gets *Performance review* first and the bond pack third. The trust that wants accounting gets it fourth, with four reports ticked. For a client with all data, every report is 100% | Data says what we *can* send, not what they *want*. Read the request first, check data second |
| 2 | **Onboard their sample** as it is (as today) | Every table and chart is found, but gets a name like `table_s2` and no data. For three samples, 20 items to connect. Typed text stays fixed: "worth $12.4m" is listed as a possible value, last quarter's commentary isn't flagged at all | Don't onboard the whole sample. Treat it as a request |
| 3 | **Pick the one closest report** | One sample of nine is fully covered. Six are covered by half or more, two by almost nothing. The closest report was guessed right 7 times out of 8 (the ninth has no right answer) | Compare page by page, then choose the starting report |
| 4 | **Match pages automatically** | By title only: 7 confident mistakes in the first 33 pages ("Performance" that is about risk). Reading the columns too: 1. On the 19 new pages: no confident mistakes, but it called 8 of the 15 we do have "new". The right page was among the first three for 34 of 37 | Never decide alone, and never say "new" alone. Show the closest three; a person picks |
| 5 | **Put the answers together** with the real rules, data check and renderer | Three client reports built from our pages, lent pages and new pages; all pass the file checks. Items left to connect: **3 instead of 20**. One client had data for only 5 of 14 fields | This is the flow. The data check comes straight after the choice of pages |

Round 5 also showed what lending a page has to handle:
- A lent page keeps the other report's footer name and accent colour.
- If one of our pages is dropped and a client's page takes its place, the app gives the new table the dropped page's
  data: a tax table was about to show our fees. The dropped page's settings must go first.
- A client's typed "$5k" can come out as if it were real data. It must be connected or confirmed as fixed wording.
- If the client insists on their own look, their table can stay and take only our data connection. Tried on one
  table: three settings to change.

## 4. Against what the app already does
| Already there | In this flow |
|---|---|
| Finding tables, charts and typed values in an upload | Used as is, to read the sample |
| Recognising cover, contents and disclosures; the shared pages | Used as is: these pages leave the comparison. Wording we don't have becomes a draft for Compliance |
| Report recommendations and the data check for a client | Kept, but moves after the choice of pages, and counts per page |
| Page previews, trying a report on a client, Release ("only some clients" makes it their own report) | Used as is for the last steps |
| Editing text, placeholders, connecting data, the ready-made tables and charts | Used as is, only for pages that are new |
| Two starting points (*From a report*, *For a client*) and the upload on step 1 | **Conflict:** three doors. One door for a client request; *From a report* stays for explaining a report |
| Uploading a new version of a report | **Conflict:** matches by position, the cause of the fees mix-up |
| Copying a page | **Missing:** works inside one report only, not between reports |
| Comparing a sample with our reports | **Missing** (only the experiment exists) |
| The inventory | **Demo only:** production needs the library's published reports |
| Disclosures by topic | **Missing:** nothing specific for sustainability or accounting yet |

## 5. Suggested flow
**Look at the sample first, but don't onboard it. Match it page by page to our reports, start from the closest one,
and build only what we don't have.** Without a sample, the same screen starts from a tick list of our pages.

1. **Who is it for, and do they have a sample?** Pick the client; add the PowerPoint if there is one.
2. **The first decision: close enough to a standard report, or custom?** The app says how many of their pages
   look like pages in our closest report, names the ones it doesn't have, and suggests one. Three quarters or more is
   "close to", half or more "partly like", less is "looks like a custom report". It is a first guess: it can be changed.
3. **Only the pages that need a look.** Their page on the left, our closest on the right. For each: *Use ours*, *Use
   theirs* or *Leave out*. The clear matches are already settled, and can be changed. Cover, contents and
   disclosures aren't listed; the shared ones are used.
4. **What the client gets:**

   | | When | Who looks after it |
   |---|---|---|
   | **1. Standard** | Every page they want is in our report. Pages they don't want are turned off | Us. All of our changes reach them, except to the pages that are off |
   | **2. Standard with inserts** | Most pages are in our report, plus a few of their own (4 match, 2 don't) | Our pages stay ours and keep getting our changes. Each insert has an owner, for this client only |
   | **3. Custom** | Few or none are in our reports | Every page has to be looked after for this one client; only our cover, contents and disclosures are shared |

   The product owner's three kinds, all in the app. Turning pages off doesn't make another kind: it is still the standard
   report, and it can be done with inserts too. An insert belongs to one client, as most
   custom reports do: it is kept with the client, there is no list of inserts to manage, and a page taken from another
   of our reports is the client's own from then on. A page of ours is never edited for one client: turn it off and
   insert theirs. If our page before an insert is removed, the insert comes last and the release step names the client.
5. **Fill the gaps.** Missing data for this client, new pages to connect, and typed values from the sample to
   connect or confirm. Nothing can be released while one is open.
6. **Try it and release.** The release step names the clients who won't see a change because they have the page off.

People manage reports, not pages: what is different for a client is one line kept with the client ("Quarterly
investment report, without Transactions"), not a setting on each page.

### If this is the flow, build in this order
1. **Built:** compare a sample with our reports, and the page-by-page screen (`otpl/compare.py`, `web/src/Compare.tsx`).
2. **Built:** the first decision, and pages of a standard report switched off for a client (`otpl/shared.py`,
   `web/src/ClientPages.tsx`).
3. **Built:** standard with inserts (`otpl/inserts.py`, `web/src/ClientPages.tsx`). A page
   from the client's file is filled from our data part by part (`otpl/connect.py`, `web/src/InsertData.tsx`): the app guesses the
   source, a person confirms it, and the client's deck is held back until every part on the page is decided.
4. **Built:** a custom report put together from their pages and ours, with our cover, contents and disclosures (`otpl/custom.py`,
   `web/src/CustomReport.tsx`). Their pages are filled the same way as inserts. It opens as that client's own report and is
   released like any other.
5. The stop on typed values, for decks that don't come through the comparison.
6. One door for client requests; then the library's reports in place of the demo ones.

### The matching as built
It compares with all ten reports (25 different pages), not only the four packs, and also reads row names and chart
categories. It was tuned on all nine samples, so two more (14 pages) were written afterwards to check it:

| | Pages we have | Right page first | Among the closest three | Confident mistakes | Said "nothing close" though we have it |
|---|---|---|---|---|---|
| Nine samples it was tuned on | 37 | 36 | 37 | 0 | 0 |
| Two new samples | 10 | 8 | 9 | 0 | 4 |

"Nothing close" is still often wrong, so the screen says what it found, never "new", and lists every other page of ours.

### How far to trust the numbers
The samples and the matching were both written here, so real decks will do worse, above all with pictures of tables and
unusual wording. Try ten real samples before setting the "half" line. An AI assistant could later suggest matches for
odd wording; the person's choice stays the same.
