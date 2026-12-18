"""Collects open HR jobs in Greater Copenhagen and within about 30 minutes of Malmo, and writes site/jobs.json.
Uses only Python's standard library and public job feeds. It never applies for anything.
To change which jobs are shown, edit ROLES, NOT_WANTED and SWEDEN below."""
import html, json, os, re, sys, time, unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "site", "jobs.json")
NOW = datetime.now(timezone.utc)
TODAY = NOW.date().isoformat()

# Municipalities within roughly 30 minutes of Malmo
SWEDEN = {"1280": "Malmö", "1281": "Lund", "1282": "Landskrona", "1231": "Burlöv", "1233": "Vellinge", "1261": "Kävlinge",
          "1262": "Lomma", "1263": "Svedala", "1230": "Staffanstorp", "1285": "Eslöv", "1287": "Trelleborg", "1264": "Skurup"}
SE_SEARCH = ["HR", "HR business partner", "HR-chef", "personalchef", "people partner", "HR-specialist", "HR-generalist", "lönespecialist", "rekryterare"]
DK_SEARCH = ["hr-partner", "hrbp", "business partner", "people partner", "hr-chef", "hr manager", "hr-konsulent", "hr consultant", "hr-koordinator", "hr coordinator",
             "hr specialist", "hr generalist", "hr-medarbejder", "hr-administration", "personalejura", "personalechef", "human resources", "employee relations",
             "people culture", "payroll", "lønkonsulent", "lønspecialist", "talent acquisition", "rekrutteringskonsulent", "organisationsudvikling"]
COPENHAGEN = """København Copenhagen Storkøbenhavn Frederiksberg Hellerup Gentofte Lyngby Gladsaxe Søborg Herlev Ballerup Glostrup Brøndby Hvidovre Rødovre
Albertslund Taastrup Høje-Taastrup Ishøj Vallensbæk Kastrup Tårnby Dragør Valby Vanløse Ørestad Nordhavn Østerbro Vesterbro Nørrebro Charlottenlund Klampenborg Virum
Holte Birkerød Hørsholm Værløse Skovlunde Bagsværd Nærum Søborg Hedehusene Greve Dyssegård Brønshøj Husum Sydhavn Amager Lundtofte Smørum Allerød Farum Lynge Vedbæk Rudersdal Furesø""".split()

# (kind, match 0-100, words in the job title). The first line that fits decides.
ROLES = [
    ("HR partner", 96, r"hr[ -]?(business[ -]?)?partner|people (&|and) culture partner|people (business )?partner|hrbp"),
    ("HR leadership", 84, r"hr[ -]?(director|direktør|direktör)|chro\b|chief (people|human)|head of (hr|people|human)|vp,? (hr|people)"),
    ("HR leadership", 94, r"(chef|leder) (for|til) hr|chef för hr|hr[ -]?(manager|chef|leder|lead\b|ansvarlig|ansvarig)|people (&|and|og) culture (manager|lead)|people manager,? hr|personalechef|personalchef|human resources? manager|hr-? og .{0,25}chef"),
    ("HR generalist", 90, r"hr[ -]?(generalist|konsulent|konsult|advisor|adviser|specialist|rådgiver|professional|officer)|people (&|and) culture (specialist|consultant|generalist)|personalekonsulent|arbejdsmiljø.{0,20}hr|human resources? (generalist|specialist|consultant)"),
    ("Labour law", 78, r"hr[ -]?juri|personalejur|ansættelsesret|arbetsrätt|labou?r law|employment law|employee relations|förhandlare|forhandl.{0,20}(hr|personale)"),
    ("HR administration", 86, r"hr[ -]?(koordinator|coordinator|administrator|administratör|assistent|assistant|medarbejder|operations|support|services?)|people operations|personaleadministra|personaladministra|hr ?(&|and|og|och) ?(payroll|løn|lön|office)"),
    ("Learning and development", 76, r"learning (&|and) development|\bl&d\b|talent (development|manage|partner)|leadership development|ledelsesudvikl|kompetenceudvikl|organi[sz]ation(al)? development|organisationsudvikl|organisationsutveckl|change manage"),
    ("Engagement and culture", 74, r"employee (experience|engagement)|employer brand|diversity|inclusion|people (&|and) culture|trivsel"),
    ("Payroll", 68, r"payroll|lønspecialist|lønkonsulent|lønmedarbejder|løn[- ](og|&)|lønningsbogholder|lönespecialist|lönekonsult|löneadministrat|lønadministra|compensation|\brewards?\b|lönechef|lønchef"),
    ("Recruitment", 66, r"recruit|rekrutter|rekryter|talent acquisition"),
    ("Other HR", 62, r"\bhr\b|human resources?|\bhrm\b|\bhris\b|personalafdeling|personaleafdeling"),
]
NOT_WANTED = re.compile(r"studie|student|studerende|praktik|intern(ship)?\b|\btrainee|graduate|elev\b|kontorelev|IT solution|elevplads|lærling|ph\.?d|postdoc|working student|"
                        r"exjobb|examensarb|sommarjobb|sommerjob|volunteer|frivillig|developer|udvikler(?!.*hr)|utvecklare|engineer|ingeniør|ingenjör|sales|sælger|säljare|"
                        r"nurse|sygeplejerske|sjuksköterska|socialrådgiver|lærer\b|lärare|software|data scientist|key account|advokat|produktion", re.I)
EXTRAS = [  # words in the ad that raise the match, with the note shown on the page
    ("Nordic role", 3, r"nordic|nordisk|norden|scandinavia|skandinavi"),
    ("International", 2, r"international|internation|global|\bEMEA\b|european|europe\b"),
    ("Labour law", 2, r"labou?r law|employment law|ansættelsesret|arbetsrätt|personalejura"),
    ("Onboarding", 1, r"onboarding|introduktion av ny"),
    ("Change work", 1, r"change management|förändringsarb|förändringsled|forandring"),
    ("Logistics", 2, r"logisti[ck]|freight|supply chain|speditör|spedition"),
    ("Danish useful", 3, r"\bdanska\b|\bdanish\b"),
    ("German useful", 3, r"\btyska\b|\bgerman\b|\btysk\b"),
    ("Management team", 1, r"ledningsgrupp|ledergruppe|management team|leadership team"),
]


def plain(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", html.unescape(text or "")))).strip()


def private(text):  # ads often name a contact person's phone and email: leave those on the ad itself
    return re.sub(r"\+?\d[\d \-()]{7,}\d", "", re.sub(r"\S+@\S+", "", text))


def shorten(text, limit=210):
    text = private(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:stop + 1] if stop > 90 else cut[:cut.rfind(" ")].rstrip(",;:") + "…"


def get(url, accept):
    for attempt in (1, 2):
        try:
            with urlopen(Request(url, headers={"User-Agent": "JobList/1.0 (personal job list)", "Accept": accept}), timeout=30) as r:
                return r.read(20_000_000)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(4)


def judge(title, text):
    """Kind of job, match score and notes, or None when the job does not fit."""
    if NOT_WANTED.search(title):
        return None
    role = next(((kind, score) for kind, score, words in ROLES if re.search(r"(?<![a-zæøåäö])(?:" + words + ")", title, re.I)), None)
    if not role:
        return None
    notes = [(note, add) for note, add, words in EXTRAS if re.search(words, title + " " + text, re.I)]
    return role[0], min(99, role[1] + min(5, sum(a for _, a in notes))), [n for n, _ in notes][:3]


def job(source, key, title, company, place, area, url, posted, deadline, text, terms):
    title = re.sub(r"\s*\|.*$", "", title) or title  # drop "| Company name" endings
    fit = judge(title, text)
    if not fit or not url.startswith("https://"):
        return None
    return {"id": f"{source}-{key}", "title": title, "company": company, "place": place, "area": area, "url": url, "posted": posted, "deadline": deadline,
            "text": shorten(text), "terms": terms, "kind": fit[0], "match": fit[1], "notes": fit[2], "source": source}


TERMS = {"Heltid": "Full time", "Deltid": "Part time", "Heltid/Deltid": "Full or part time", "Tills vidare": "Permanent", "6 månader eller längre": "6 months or longer",
         "3 månader – upp till 6 månader": "3 to 6 months", "6 månader – upp till 12 månader": "6 to 12 months", "11 dagar – upp till 3 månader": "Up to 3 months"}


def sweden():
    found = {}
    for words in SE_SEARCH:
        query = urlencode([("q", words), ("limit", 100), ("sort", "pubdate-desc")] + [("municipality", c) for c in SWEDEN])
        for h in json.loads(get("https://jobsearch.api.jobtechdev.se/search?" + query, "application/json"))["hits"]:
            spot = h.get("workplace_address") or {}
            code = spot.get("municipality_code")
            if code not in SWEDEN or h.get("removed"):
                continue
            terms = [t for t in (((h.get(k) or {}).get("label") or "") for k in ("working_hours_type", "duration")) if t]
            found[h["id"]] = job("Platsbanken", h["id"], plain(h.get("headline")), plain((h.get("employer") or {}).get("name")), SWEDEN[code], "Malmö area",
                                 h.get("webpage_url") or "", (h.get("publication_date") or "")[:10], (h.get("application_deadline") or "")[:10],
                                 plain((h.get("description") or {}).get("text")), ", ".join(TERMS.get(t, t) for t in terms))
        time.sleep(0.5)
    return found


def items(data):
    for node in ET.fromstring(data).iter("item"):
        f = {c.tag.split("}")[-1]: c.text or "" for c in node}
        try:
            f["day"] = parsedate_to_datetime(f["pubDate"].strip()).date().isoformat()
        except (KeyError, ValueError, TypeError):
            f["day"] = ""
        yield f


def squash(text):
    text = text.lower().replace("ø", "o").replace("æ", "ae").replace("å", "aa")
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFD", text))


def jobindex():
    found, seen = {}, 0
    town = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, COPENHAGEN)) + r")(?!\w)")
    # Jobindex answers slowly: stop after four minutes, and start at another title each time so that all get their turn
    began, turn = time.monotonic(), NOW.timetuple().tm_yday * 12 + NOW.hour // 2
    start = turn * 11 % len(DK_SEARCH)
    for words in DK_SEARCH[start:] + DK_SEARCH[:start]:
        if time.monotonic() - began > 240:
            break
        try:
            ads = list(items(get("https://www.jobindex.dk/jobsoegning.rss?" + urlencode({"q": words}), "application/rss+xml")))  # all of Denmark
        except (OSError, ET.ParseError) as e:
            print(f"   {words}: no answer ({e})")
            ads = []
        for f in ads:
            seen += 1
            link = re.sub("^http:", "https:", f.get("link", "").strip())
            headline, text = plain(f.get("title")), plain(f.get("description"))
            title, _, company = headline.rpartition(", ")
            if text.startswith(title):  # the text repeats the title, then names the town
                text = text[len(title):].strip()
            spot = town.search(text[:60])
            if title and not spot and judge(title, ""):  # elsewhere in Denmark, or a town to add to COPENHAGEN
                print("   skipped for its place:", title, "|", text[:40])
            if title and spot:
                place = "Copenhagen" if spot[1] in ("København", "Storkøbenhavn") else spot[1]
                text = re.sub(r"^.{0,30}?" + re.escape(spot[1]) + r"( [KVNSØ]{1,2}\b)?\W*", "", text)
                key = link.rstrip("/").split("/")[-1]
                found[key] = job("Jobindex", key, title.strip(), company, place, "Copenhagen", link, f["day"], "", text, "")
        time.sleep(1.5)
    print(f"Jobindex: {seen} ads read")
    if not seen:
        raise OSError("no answer")
    return found


SOURCES = {"Platsbanken": sweden, "Jobindex": jobindex}


def main():
    try:
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {"jobs": [], "sources": {}}
    jobs, sources, fresh = [], {}, 0
    for name, collect in SOURCES.items():
        try:
            found = [j for j in collect().values() if j]
            if name == "Jobindex":
                month = (NOW - timedelta(days=30)).date().isoformat()
                now_ids = {j["id"] for j in found}
                for j in old["jobs"]:
                    if j["source"] == name and j["id"] not in now_ids and j["posted"] >= month and judge(j["title"], j["text"]):
                        found.append(j)
            if not found:
                raise ValueError("no matching jobs in the answer")
            sources[name] = {"updated": NOW.isoformat(timespec="minutes"), "count": len(found)}
            fresh += 1
            print(f"{name}: {len(found)} matching jobs")
        except Exception as e:  # one broken source must not stop the others: keep its last list for three days
            print(f"{name}: failed ({type(e).__name__}: {e})")
            last = (old.get("sources") or {}).get(name)
            found = []
            if last and NOW - datetime.fromisoformat(last["updated"]) < timedelta(days=3):
                sources[name] = last
                found = [j for j in old["jobs"] if j["source"] == name]
        jobs += found
    if not fresh:
        sys.exit("No job source could be reached.")
    oldest = (NOW - timedelta(days=60)).date().isoformat()
    kept, seen = [], set()
    for j in sorted(jobs, key=lambda j: (j["match"], j["posted"]), reverse=True):
        same = (squash(j["title"]), squash(j["company"])[:12])
        if same in seen or j["deadline"] and j["deadline"] < TODAY or not j["deadline"] and j["posted"] < oldest:
            continue
        seen.add(same)
        kept.append(j)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"updated": NOW.isoformat(timespec="minutes"), "sources": sources, "jobs": kept}, f, ensure_ascii=False, indent=1)
    print(len(kept), "jobs saved")


if __name__ == "__main__":
    main()
