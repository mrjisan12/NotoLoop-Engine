"""Baseline academic study levels and institutions matching notoloop-aurora."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DocumentType, Institution, StudyLevel, Subject

STUDY_LEVEL_CATALOG: tuple[dict, ...] = (
    {
        "code": "university",
        "name": "University",
        "subtitle": "Undergraduate, Graduate & Masters",
        "badge": "Higher Ed",
        "sort_order": 1,
    },
    {
        "code": "olevel",
        "name": "O Level (Cambridge / Edexcel)",
        "subtitle": "IGCSE & GCE Ordinary Level",
        "badge": "English Medium",
        "sort_order": 2,
    },
    {
        "code": "alevel",
        "name": "A Level (Cambridge / Edexcel)",
        "subtitle": "IAL & GCE Advanced Level",
        "badge": "English Medium",
        "sort_order": 3,
    },
    {
        "code": "college",
        "name": "College (HSC)",
        "subtitle": "Higher Secondary Certificate",
        "badge": "HSC",
        "sort_order": 4,
    },
    {
        "code": "school",
        "name": "School (Class 6 - 10)",
        "subtitle": "Secondary School Certificate (SSC)",
        "badge": "SSC",
        "sort_order": 5,
    },
)

INSTITUTION_CATALOG: tuple[dict, ...] = (
    # University
    {"slug": "nsu", "study_level": "university", "name": "North South University", "short_name": "NSU", "category": "Private University", "location": "Bashundhara, Dhaka", "is_popular": False},
    {"slug": "brac", "study_level": "university", "name": "BRAC University", "short_name": "BRACU", "category": "Private University", "location": "Merul Badda, Dhaka", "is_popular": False},
    {"slug": "iub", "study_level": "university", "name": "Independent University, Bangladesh", "short_name": "IUB", "category": "Private University", "location": "Bashundhara, Dhaka", "is_popular": False},
    {"slug": "aiub", "study_level": "university", "name": "American International University-Bangladesh", "short_name": "AIUB", "category": "Private University", "location": "Kuratoli, Dhaka", "is_popular": False},
    {"slug": "du", "study_level": "university", "name": "University of Dhaka", "short_name": "DU", "category": "Public University", "location": "Nilkhet, Dhaka", "is_popular": False},
    {"slug": "buet", "study_level": "university", "name": "Bangladesh University of Engineering and Technology", "short_name": "BUET", "category": "Public Engineering University", "location": "Palashi, Dhaka", "is_popular": False},
    {"slug": "ewu", "study_level": "university", "name": "East West University", "short_name": "EWU", "category": "Private University", "location": "Aftabnagar, Dhaka", "is_popular": False},
    {"slug": "uiu", "study_level": "university", "name": "United International University", "short_name": "UIU", "category": "Private University", "location": "Madani Avenue, Dhaka", "is_popular": False},
    {"slug": "aust", "study_level": "university", "name": "Ahsanullah University of Science and Technology", "short_name": "AUST", "category": "Private University", "location": "Tejgaon, Dhaka", "is_popular": False},
    {"slug": "bup", "study_level": "university", "name": "Bangladesh University of Professionals", "short_name": "BUP", "category": "Public Military-Affiliated University", "location": "Mirpur Cantonment, Dhaka", "is_popular": False},
    {"slug": "diu", "study_level": "university", "name": "Daffodil International University", "short_name": "DIU", "category": "Private University", "location": "Ashulia, Dhaka", "is_popular": False},
    {"slug": "ju", "study_level": "university", "name": "Jahangirnagar University", "short_name": "JU", "category": "Public Autonomous University", "location": "Savar, Dhaka", "is_popular": False},
    {"slug": "cu", "study_level": "university", "name": "University of Chittagong", "short_name": "CU", "category": "Public University", "location": "Chittagong", "is_popular": False},
    {"slug": "ru", "study_level": "university", "name": "University of Rajshahi", "short_name": "RU", "category": "Public University", "location": "Rajshahi", "is_popular": False},
    {"slug": "sust", "study_level": "university", "name": "Shahjalal University of Science and Technology", "short_name": "SUST", "category": "Public University", "location": "Sylhet", "is_popular": False},
    # O-Level
    {"slug": "mastermind_o", "study_level": "olevel", "name": "Mastermind English Medium School", "short_name": "Mastermind", "category": "Cambridge & Edexcel O-Level", "location": "Dhanmondi / Uttara, Dhaka", "is_popular": False},
    {"slug": "scholastica_o", "study_level": "olevel", "name": "Scholastica Junior & Middle School", "short_name": "Scholastica", "category": "Cambridge Assessment", "location": "Uttara / Mirpur / Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "sunnydale_o", "study_level": "olevel", "name": "Sunnydale School", "short_name": "Sunnydale", "category": "Cambridge IGCSE & GCE O-Level", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "sunbeams_o", "study_level": "olevel", "name": "Sunbeams School", "short_name": "Sunbeams", "category": "Cambridge International", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "mapleleaf_o", "study_level": "olevel", "name": "Maple Leaf International School", "short_name": "Maple Leaf", "category": "Pearson Edexcel & Cambridge", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "southbreeze_o", "study_level": "olevel", "name": "South Breeze School", "short_name": "South Breeze", "category": "Cambridge IGCSE", "location": "Uttara / Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "agakhan_o", "study_level": "olevel", "name": "The Aga Khan School, Dhaka", "short_name": "Aga Khan", "category": "IB & Cambridge Assessment", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "dps_sts_o", "study_level": "olevel", "name": "DPS STS School Dhaka", "short_name": "DPS STS", "category": "Cambridge International", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "ihsb_o", "study_level": "olevel", "name": "International Hope School Bangladesh", "short_name": "IHSB", "category": "Cambridge & Edexcel", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "ausis_o", "study_level": "olevel", "name": "Australian International School", "short_name": "AUSIS", "category": "Australian & Cambridge Curriculum", "location": "Baridhara, Dhaka", "is_popular": False},
    {"slug": "playpen_o", "study_level": "olevel", "name": "Playpen International School", "short_name": "Playpen", "category": "Cambridge Assessment", "location": "Bashundhara, Dhaka", "is_popular": False},
    {"slug": "oxford_o", "study_level": "olevel", "name": "Oxford International School", "short_name": "OIS", "category": "Edexcel & Cambridge Curriculum", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "british_council_o", "study_level": "olevel", "name": "British Council Private Candidate", "short_name": "British Council", "category": "Independent / Private Registration", "location": "Dhaka / Chattogram / Sylhet", "is_popular": False},
    # A-Level
    {"slug": "mastermind_a", "study_level": "alevel", "name": "Mastermind English Medium School (Senior Campus)", "short_name": "Mastermind A-Level", "category": "Cambridge & Edexcel A-Level", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "scholastica_a", "study_level": "alevel", "name": "Scholastica Senior Campus", "short_name": "Scholastica A-Level", "category": "Cambridge International A-Level", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "sunnydale_a", "study_level": "alevel", "name": "Sunnydale Senior Section", "short_name": "Sunnydale A-Level", "category": "Cambridge & Edexcel IAL", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "sunbeams_a", "study_level": "alevel", "name": "Sunbeams Senior Campus", "short_name": "Sunbeams A-Level", "category": "Cambridge International", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "mapleleaf_a", "study_level": "alevel", "name": "Maple Leaf International (Senior Section)", "short_name": "Maple Leaf A-Level", "category": "Pearson Edexcel & Cambridge", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "southbreeze_a", "study_level": "alevel", "name": "South Breeze Senior Campus", "short_name": "South Breeze A-Level", "category": "Cambridge Assessment", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "cardiff_a", "study_level": "alevel", "name": "Cardiff International School Dhaka", "short_name": "Cardiff", "category": "Cambridge & Edexcel A-Levels", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "ess_a", "study_level": "alevel", "name": "European Standard School (Senior Campus)", "short_name": "ESS A-Level", "category": "Cambridge Assessment", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "manarat_a", "study_level": "alevel", "name": "Manarat Dhaka International College", "short_name": "Manarat", "category": "Cambridge Curriculum", "location": "Gulshan, Dhaka", "is_popular": False},
    {"slug": "oxford_a", "study_level": "alevel", "name": "Oxford International School (A Levels)", "short_name": "OIS A-Level", "category": "Edexcel IAL Curriculum", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "british_council_a", "study_level": "alevel", "name": "British Council Private Candidate (A Level)", "short_name": "British Council", "category": "Independent Registration", "location": "Dhaka / Chattogram", "is_popular": False},
    # College (HSC)
    {"slug": "ndc", "study_level": "college", "name": "Notre Dame College, Dhaka", "short_name": "NDC", "category": "HSC Science & Commerce", "location": "Motijheel, Dhaka", "is_popular": False},
    {"slug": "hcc", "study_level": "college", "name": "Holy Cross College, Dhaka", "short_name": "Holy Cross", "category": "HSC Science & Commerce", "location": "Tejgaon, Dhaka", "is_popular": False},
    {"slug": "dhaka_college", "study_level": "college", "name": "Dhaka College", "short_name": "Dhaka College", "category": "Government College", "location": "Mirpur Road, Dhaka", "is_popular": False},
    {"slug": "rajuk_college", "study_level": "college", "name": "Rajuk Uttara Model College", "short_name": "RUMC College", "category": "National Curriculum (Bangla & English Version)", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "vnc_college", "study_level": "college", "name": "Viqarunnisa Noon School & College", "short_name": "VNC College", "category": "Girls College (Bangla & English Version)", "location": "Bailey Road, Dhaka", "is_popular": False},
    {"slug": "adamjee_college", "study_level": "college", "name": "Adamjee Cantonment College", "short_name": "ACC", "category": "Cantonment Board College", "location": "Dhaka Cantonment, Dhaka", "is_popular": False},
    {"slug": "drmc_college", "study_level": "college", "name": "Dhaka Residential Model College", "short_name": "DRMC College", "category": "Autonomous College", "location": "Mohammadpur, Dhaka", "is_popular": False},
    {"slug": "st_joseph_college", "study_level": "college", "name": "St. Joseph Higher Secondary School & College", "short_name": "St. Joseph College", "category": "Christian Mission College", "location": "Mohammadpur, Dhaka", "is_popular": False},
    {"slug": "bnmpc_college", "study_level": "college", "name": "Birshreshtha Noor Mohammad Public College", "short_name": "BNMPC", "category": "BGB Public College", "location": "Pilkhana, Dhaka", "is_popular": False},
    {"slug": "ideal_college", "study_level": "college", "name": "Ideal College, Central Road", "short_name": "Ideal Central", "category": "Private College", "location": "Dhanmondi, Dhaka", "is_popular": False},
    {"slug": "chittagong_college", "study_level": "college", "name": "Chittagong College", "short_name": "CTG College", "category": "Government College", "location": "Chittagong", "is_popular": False},
    {"slug": "rajshahi_college", "study_level": "college", "name": "Rajshahi College", "short_name": "Rajshahi College", "category": "Government College", "location": "Rajshahi", "is_popular": False},
    # School (SSC)
    {"slug": "ideal_school", "study_level": "school", "name": "Ideal School and College, Motijheel", "short_name": "Ideal Motijheel", "category": "SSC Secondary School", "location": "Motijheel / Banasree / Mugda, Dhaka", "is_popular": False},
    {"slug": "vnc_school", "study_level": "school", "name": "Viqarunnisa Noon School", "short_name": "VNC School", "category": "Girls High School", "location": "Bailey Road / Dhanmondi / Azimpur, Dhaka", "is_popular": False},
    {"slug": "st_joseph_school", "study_level": "school", "name": "St. Joseph Higher Secondary School (High School Section)", "short_name": "St. Joseph High", "category": "Boys High School", "location": "Mohammadpur, Dhaka", "is_popular": False},
    {"slug": "drmc_school", "study_level": "school", "name": "Dhaka Residential Model School", "short_name": "DRMC High", "category": "Boys Secondary School", "location": "Mohammadpur, Dhaka", "is_popular": False},
    {"slug": "motijheel_govt", "study_level": "school", "name": "Motijheel Government Boys' High School", "short_name": "Motijheel Govt Boys", "category": "Government School", "location": "Motijheel, Dhaka", "is_popular": False},
    {"slug": "govt_lab", "study_level": "school", "name": "Government Laboratory High School, Dhaka", "short_name": "Govt Lab", "category": "Government Model School", "location": "New Market, Dhaka", "is_popular": False},
    {"slug": "rajuk_school", "study_level": "school", "name": "Rajuk Uttara Model School", "short_name": "RUMC School", "category": "National Curriculum (Bangla & English Version)", "location": "Uttara, Dhaka", "is_popular": False},
    {"slug": "st_gregory", "study_level": "school", "name": "Saint Gregory's High School & College", "short_name": "St. Gregory's", "category": "Historic High School", "location": "Luxmibazar, Old Dhaka", "is_popular": False},
    {"slug": "monipur_school", "study_level": "school", "name": "Monipur High School & College", "short_name": "Monipur School", "category": "Secondary School", "location": "Mirpur, Dhaka", "is_popular": False},
    {"slug": "mirzapur_cadet", "study_level": "school", "name": "Mirzapur Cadet College", "short_name": "MCC", "category": "Military Cadet College (Class 7-12)", "location": "Tangail", "is_popular": False},
    {"slug": "faujdarhat_cadet", "study_level": "school", "name": "Faujdarhat Cadet College", "short_name": "FCC", "category": "Military Cadet College (Class 7-12)", "location": "Chattogram", "is_popular": False},
)


DOCUMENT_TYPE_CATALOG: tuple[dict, ...] = (
    {
        "slug": "notes",
        "name": "Notes",
        "description": "Lecture notes, class summaries, and chapter explanations",
        "sort_order": 1,
    },
    {
        "slug": "question_bank",
        "name": "Question Bank",
        "description": "Topic-wise practice problems and solved question collections",
        "sort_order": 2,
    },
    {
        "slug": "past_paper",
        "name": "Past Paper",
        "description": "Previous midterm and final exam papers with solutions",
        "sort_order": 3,
    },
    {
        "slug": "study_guide",
        "name": "Study Guide",
        "description": "Structured course revision guides and exam roadmaps",
        "sort_order": 4,
    },
    {
        "slug": "formula_sheet",
        "name": "Formula Sheet",
        "description": "Condensed formula, equation, and quick-reference sheets",
        "sort_order": 5,
    },
)

SUBJECT_CATALOG: tuple[str, ...] = (
    "Computer Science (CSE)",
    "Business Administration (BBA)",
    "Economics",
    "Electrical Engineering (EEE)",
    "Mathematics",
    "Physics",
    "Chemistry",
    "Biology & Life Sciences",
    "Law & Human Rights",
    "Pharmacy",
    "Civil Engineering (CE)",
    "English Literature",
    "Accounting & Finance",
    "Architecture",
)


async def ensure_study_levels(db: AsyncSession) -> dict[str, StudyLevel]:
    """Idempotently ensure all core study levels exist without overwriting admin edits."""
    existing = {level.code: level for level in (await db.scalars(select(StudyLevel))).all()}
    for item in STUDY_LEVEL_CATALOG:
        if item["code"] not in existing:
            level = StudyLevel(**item, is_active=True)
            db.add(level)
            existing[item["code"]] = level
    await db.flush()
    return existing


async def ensure_document_types(db: AsyncSession) -> dict[str, DocumentType]:
    """Idempotently ensure core fixed document types exist without overwriting admin edits."""
    existing = {dt.slug: dt for dt in (await db.scalars(select(DocumentType))).all()}
    existing_names = {dt.name.lower() for dt in existing.values()}
    for item in DOCUMENT_TYPE_CATALOG:
        if item["slug"] not in existing and item["name"].lower() not in existing_names:
            dt = DocumentType(**item, is_active=True)
            db.add(dt)
            existing[item["slug"]] = dt
            existing_names.add(item["name"].lower())
    await db.flush()
    return existing


async def ensure_subjects(db: AsyncSession) -> dict[str, Subject]:
    """Idempotently ensure core baseline subjects exist without overwriting admin edits."""
    existing = {subj.name.lower(): subj for subj in (await db.scalars(select(Subject))).all()}
    for name in SUBJECT_CATALOG:
        if name.lower() not in existing:
            subj = Subject(name=name, is_active=True)
            db.add(subj)
            existing[name.lower()] = subj
    await db.flush()
    return existing


async def seed_academic_catalog(db: AsyncSession) -> dict[str, StudyLevel]:
    """Idempotently seed study levels, document types, subjects, and institutions."""
    levels = await ensure_study_levels(db)
    await ensure_document_types(db)
    await ensure_subjects(db)
    existing_slugs = set((await db.scalars(select(Institution.slug))).all())
    existing_pairs = {
        (row.study_level_id, row.name.lower())
        for row in (await db.scalars(select(Institution))).all()
    }
    for item in INSTITUTION_CATALOG:
        level = levels[item["study_level"]]
        if item["slug"] in existing_slugs or (level.id, item["name"].lower()) in existing_pairs:
            continue
        db.add(
            Institution(
                study_level_id=level.id,
                slug=item["slug"],
                name=item["name"],
                short_name=item["short_name"],
                category=item["category"],
                location=item["location"],
                is_popular=item["is_popular"],
                is_verified=True,
                is_active=True,
            )
        )
        existing_slugs.add(item["slug"])
        existing_pairs.add((level.id, item["name"].lower()))
    await db.flush()
    return levels
