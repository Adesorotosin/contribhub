import sqlite3
from datetime import date, datetime, timedelta


DATABASE_NAME = "contribhub.db"


# ============================================================
# DATABASE CONNECTION
# ============================================================

def get_connection():
    connection = sqlite3.connect(DATABASE_NAME)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# ============================================================
# INITIALIZE DATABASE
# ============================================================

def initialize_database():

    connection = get_connection()
    cursor = connection.cursor()

    # --------------------------------------------------------
    # ORGANIZATIONS
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS organizations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            invite_code TEXT UNIQUE NOT NULL,
            created_by INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --------------------------------------------------------
    # MEMBERS
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            telegram_id INTEGER UNIQUE NOT NULL,
            full_name TEXT NOT NULL,
            phone TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # --------------------------------------------------------
    # ORGANIZATION MEMBERS
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS organization_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            organization_id INTEGER NOT NULL,
            member_id INTEGER NOT NULL,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            UNIQUE(organization_id, member_id),

            FOREIGN KEY (organization_id)
                REFERENCES organizations(id)
                ON DELETE CASCADE,

            FOREIGN KEY (member_id)
                REFERENCES members(id)
                ON DELETE CASCADE
        )
    """)

    # --------------------------------------------------------
    # CONTRIBUTION SCHEMES
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contribution_schemes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            organization_id INTEGER NOT NULL,

            name TEXT NOT NULL,

            amount REAL NOT NULL,

            frequency TEXT NOT NULL,

            due_day TEXT,

            active INTEGER NOT NULL DEFAULT 1,

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (organization_id)
                REFERENCES organizations(id)
                ON DELETE CASCADE
        )
    """)

    # --------------------------------------------------------
    # CONTRIBUTIONS
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contributions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            member_id INTEGER NOT NULL,

            scheme_id INTEGER NOT NULL,

            amount REAL NOT NULL,

            payment_status TEXT NOT NULL DEFAULT 'pending',

            payment_method TEXT,

            contribution_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (member_id)
                REFERENCES members(id)
                ON DELETE CASCADE,

            FOREIGN KEY (scheme_id)
                REFERENCES contribution_schemes(id)
                ON DELETE CASCADE
        )
    """)

    # --------------------------------------------------------
    # CONTRIBUTION OBLIGATIONS
    #
    # This represents money a member is EXPECTED to pay.
    # --------------------------------------------------------

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS contribution_obligations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,

            member_id INTEGER NOT NULL,

            scheme_id INTEGER NOT NULL,

            due_date TEXT NOT NULL,

            amount REAL NOT NULL,

            status TEXT NOT NULL DEFAULT 'pending',

            paid_at TIMESTAMP,

            payment_method TEXT,

            payment_reference TEXT,

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (member_id)
                REFERENCES members(id)
                ON DELETE CASCADE,

            FOREIGN KEY (scheme_id)
                REFERENCES contribution_schemes(id)
                ON DELETE CASCADE,

            UNIQUE(member_id, scheme_id, due_date)
        )
    """)

    connection.commit()
    connection.close()


# ============================================================
# DATABASE MIGRATION
# ============================================================

def migrate_database():

    connection = get_connection()
    cursor = connection.cursor()

    # --------------------------------------------------------
    # Organizations
    # --------------------------------------------------------

    cursor.execute("""
        PRAGMA table_info(organizations)
    """)

    organization_columns = [
        column["name"]
        for column in cursor.fetchall()
    ]

    if "created_by" not in organization_columns:

        cursor.execute("""
            ALTER TABLE organizations
            ADD COLUMN created_by INTEGER
        """)

    # --------------------------------------------------------
    # Contribution schemes
    # --------------------------------------------------------

    cursor.execute("""
        PRAGMA table_info(contribution_schemes)
    """)

    scheme_columns = [
        column["name"]
        for column in cursor.fetchall()
    ]

    if "active" not in scheme_columns:

        cursor.execute("""
            ALTER TABLE contribution_schemes
            ADD COLUMN active INTEGER NOT NULL DEFAULT 1
        """)

    connection.commit()
    connection.close()


# ============================================================
# MEMBERS
# ============================================================

def get_member_by_telegram_id(telegram_id):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM members
        WHERE telegram_id = ?
    """, (telegram_id,))

    member = cursor.fetchone()

    connection.close()

    return member


def get_member_by_id(member_id):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM members
        WHERE id = ?
    """, (member_id,))

    member = cursor.fetchone()

    connection.close()

    return member


def create_member(
    telegram_id,
    full_name,
    phone
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO members (
            telegram_id,
            full_name,
            phone
        )
        VALUES (?, ?, ?)
    """, (
        telegram_id,
        full_name,
        phone
    ))

    connection.commit()

    member_id = cursor.lastrowid

    connection.close()

    return member_id


# ============================================================
# ORGANIZATIONS
# ============================================================

def create_organization(
    name,
    invite_code,
    created_by
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO organizations (
            name,
            invite_code,
            created_by
        )
        VALUES (?, ?, ?)
    """, (
        name,
        invite_code,
        created_by
    ))

    connection.commit()

    organization_id = cursor.lastrowid

    connection.close()

    return organization_id


def get_organization_by_invite_code(
    invite_code
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM organizations
        WHERE invite_code = ?
    """, (invite_code,))

    organization = cursor.fetchone()

    connection.close()

    return organization


def get_organization_by_id(
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM organizations
        WHERE id = ?
    """, (organization_id,))

    organization = cursor.fetchone()

    connection.close()

    return organization


# ============================================================
# ORGANIZATION MEMBERSHIP
# ============================================================

def add_member_to_organization(
    organization_id,
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT OR IGNORE INTO organization_members (
            organization_id,
            member_id
        )
        VALUES (?, ?)
    """, (
        organization_id,
        member_id
    ))

    connection.commit()

    connection.close()


def get_member_organizations(
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT organizations.*
        FROM organizations

        INNER JOIN organization_members
            ON organizations.id =
               organization_members.organization_id

        WHERE organization_members.member_id = ?

        ORDER BY organizations.name
    """, (member_id,))

    organizations = cursor.fetchall()

    connection.close()

    return organizations


def get_organization_members(
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            members.*

        FROM members

        INNER JOIN organization_members
            ON members.id =
               organization_members.member_id

        WHERE organization_members.organization_id = ?

        ORDER BY members.full_name
    """, (organization_id,))

    members = cursor.fetchall()

    connection.close()

    return members


def is_member_of_organization(
    organization_id,
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT id
        FROM organization_members

        WHERE organization_id = ?
        AND member_id = ?
    """, (
        organization_id,
        member_id
    ))

    result = cursor.fetchone()

    connection.close()

    return result is not None


# ============================================================
# CONTRIBUTION SCHEMES
# ============================================================

def create_contribution_scheme(
    organization_id,
    name,
    amount,
    frequency,
    due_day
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT INTO contribution_schemes (
            organization_id,
            name,
            amount,
            frequency,
            due_day
        )
        VALUES (?, ?, ?, ?, ?)
    """, (
        organization_id,
        name,
        amount,
        frequency,
        due_day
    ))

    connection.commit()

    scheme_id = cursor.lastrowid

    connection.close()

    return scheme_id


def get_contribution_schemes(
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes

        WHERE organization_id = ?

        AND active = 1

        ORDER BY id DESC
    """, (organization_id,))

    schemes = cursor.fetchall()

    connection.close()

    return schemes


def get_scheme_by_id(
    scheme_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes
        WHERE id = ?
    """, (scheme_id,))

    scheme = cursor.fetchone()

    connection.close()

    return scheme


# ============================================================
# CONTRIBUTION OBLIGATIONS
# ============================================================

def create_obligation(
    member_id,
    scheme_id,
    due_date,
    amount
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        INSERT OR IGNORE INTO contribution_obligations (
            member_id,
            scheme_id,
            due_date,
            amount,
            status
        )
        VALUES (?, ?, ?, ?, 'pending')
    """, (
        member_id,
        scheme_id,
        due_date,
        amount
    ))

    connection.commit()

    obligation_id = cursor.lastrowid

    connection.close()

    return obligation_id


def create_obligations_for_scheme(
    scheme_id
):

    connection = get_connection()
    cursor = connection.cursor()

    # Get scheme
    cursor.execute("""
        SELECT *
        FROM contribution_schemes
        WHERE id = ?
    """, (scheme_id,))

    scheme = cursor.fetchone()

    if not scheme:

        connection.close()
        return 0

    # Get all members
    cursor.execute("""
        SELECT member_id
        FROM organization_members
        WHERE organization_id = ?
    """, (scheme["organization_id"],))

    members = cursor.fetchall()

    # Determine first due date
    today = date.today()

    if scheme["frequency"] == "weekly":

        days = [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday"
        ]

        target_day = scheme["due_day"]

        if target_day not in days:

            due_date = today

        else:

            target_index = days.index(target_day)
            current_index = today.weekday()

            days_until = (
                target_index - current_index
            ) % 7

            due_date = (
                today +
                timedelta(days=days_until)
            )

    elif scheme["frequency"] == "monthly":

        try:
            target_day = int(
                scheme["due_day"]
            )
        except:
            target_day = today.day

        # For the MVP, use this month if possible.
        try:
            due_date = date(
                today.year,
                today.month,
                target_day
            )
        except ValueError:
            due_date = today

        # If already passed, use next month.
        if due_date < today:

            if today.month == 12:

                next_year = today.year + 1
                next_month = 1

            else:

                next_year = today.year
                next_month = today.month + 1

            try:

                due_date = date(
                    next_year,
                    next_month,
                    target_day
                )

            except ValueError:

                due_date = date(
                    next_year,
                    next_month,
                    1
                )

    else:

        due_date = today

    created = 0

    # Create obligation for every member
    for member in members:

        cursor.execute("""
            INSERT OR IGNORE INTO contribution_obligations (
                member_id,
                scheme_id,
                due_date,
                amount,
                status
            )
            VALUES (?, ?, ?, ?, 'pending')
        """, (
            member["member_id"],
            scheme_id,
            due_date.isoformat(),
            scheme["amount"]
        ))

        if cursor.rowcount > 0:
            created += 1

    connection.commit()
    connection.close()

    return created


def create_obligations_for_member(
    member_id,
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes

        WHERE organization_id = ?

        AND active = 1
    """, (organization_id,))

    schemes = cursor.fetchall()

    connection.close()

    created = 0

    for scheme in schemes:

        created += create_obligations_for_scheme_for_member(
            scheme["id"],
            member_id
        )

    return created


def create_obligations_for_scheme_for_member(
    scheme_id,
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes
        WHERE id = ?
    """, (scheme_id,))

    scheme = cursor.fetchone()

    if not scheme:

        connection.close()
        return 0

    today = date.today()

    if scheme["frequency"] == "weekly":

        days = [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday"
        ]

        if scheme["due_day"] in days:

            target_index = days.index(
                scheme["due_day"]
            )

            current_index = today.weekday()

            days_until = (
                target_index - current_index
            ) % 7

            due_date = (
                today +
                timedelta(days=days_until)
            )

        else:

            due_date = today

    elif scheme["frequency"] == "monthly":

        try:
            target_day = int(
                scheme["due_day"]
            )

            due_date = date(
                today.year,
                today.month,
                target_day
            )

            if due_date < today:

                if today.month == 12:

                    due_date = date(
                        today.year + 1,
                        1,
                        target_day
                    )

                else:

                    due_date = date(
                        today.year,
                        today.month + 1,
                        target_day
                    )

        except:

            due_date = today

    else:

        due_date = today

    cursor.execute("""
        INSERT OR IGNORE INTO contribution_obligations (
            member_id,
            scheme_id,
            due_date,
            amount,
            status
        )
        VALUES (?, ?, ?, ?, 'pending')
    """, (
        member_id,
        scheme_id,
        due_date.isoformat(),
        scheme["amount"]
    ))

    created = cursor.rowcount

    connection.commit()
    connection.close()

    return created


def get_member_obligations(
    member_id,
    organization_id,
    status=None
):

    connection = get_connection()
    cursor = connection.cursor()

    query = """
        SELECT
            contribution_obligations.*,
            contribution_schemes.name AS scheme_name

        FROM contribution_obligations

        INNER JOIN contribution_schemes
            ON contribution_obligations.scheme_id =
               contribution_schemes.id

        WHERE contribution_obligations.member_id = ?

        AND contribution_schemes.organization_id = ?
    """

    parameters = [
        member_id,
        organization_id
    ]

    if status:

        query += """
            AND contribution_obligations.status = ?
        """

        parameters.append(status)

    query += """
        ORDER BY contribution_obligations.due_date ASC
    """

    cursor.execute(
        query,
        parameters
    )

    obligations = cursor.fetchall()

    connection.close()

    return obligations


def get_obligation_by_id(
    obligation_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            contribution_obligations.*,

            contribution_schemes.name AS scheme_name,

            contribution_schemes.organization_id,

            members.full_name,

            members.telegram_id

        FROM contribution_obligations

        INNER JOIN contribution_schemes
            ON contribution_obligations.scheme_id =
               contribution_schemes.id

        INNER JOIN members
            ON contribution_obligations.member_id =
               members.id

        WHERE contribution_obligations.id = ?
    """, (obligation_id,))

    obligation = cursor.fetchone()

    connection.close()

    return obligation


# ============================================================
# PAYMENT SUBMISSION
# ============================================================

def submit_payment(
    obligation_id,
    payment_method,
    payment_reference
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE contribution_obligations

        SET
            status = 'payment_submitted',
            payment_method = ?,
            payment_reference = ?

        WHERE id = ?

        AND status = 'pending'
    """, (
        payment_method,
        payment_reference,
        obligation_id
    ))

    connection.commit()

    updated = cursor.rowcount

    connection.close()

    return updated


# ============================================================
# CONFIRM PAYMENT
# ============================================================

def confirm_payment(
    obligation_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE contribution_obligations

        SET
            status = 'paid',
            paid_at = CURRENT_TIMESTAMP

        WHERE id = ?

        AND status = 'payment_submitted'
    """, (obligation_id,))

    updated = cursor.rowcount

    # Also create a contribution record
    if updated:

        cursor.execute("""
            SELECT
                member_id,
                scheme_id,
                amount,
                payment_method

            FROM contribution_obligations

            WHERE id = ?
        """, (obligation_id,))

        obligation = cursor.fetchone()

        if obligation:

            cursor.execute("""
                INSERT INTO contributions (
                    member_id,
                    scheme_id,
                    amount,
                    payment_status,
                    payment_method
                )
                VALUES (?, ?, ?, 'paid', ?)
            """, (
                obligation["member_id"],
                obligation["scheme_id"],
                obligation["amount"],
                obligation["payment_method"]
            ))

    connection.commit()
    connection.close()

    return updated


# ============================================================
# REJECT PAYMENT
# ============================================================

def reject_payment(
    obligation_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE contribution_obligations

        SET
            status = 'pending',
            payment_method = NULL,
            payment_reference = NULL

        WHERE id = ?

        AND status = 'payment_submitted'
    """, (obligation_id,))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


# ============================================================
# ORGANIZATION PAYMENT SUBMISSIONS
# ============================================================

def get_pending_payment_submissions(
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            contribution_obligations.*,

            contribution_schemes.name AS scheme_name,

            members.full_name,

            members.telegram_id

        FROM contribution_obligations

        INNER JOIN contribution_schemes
            ON contribution_obligations.scheme_id =
               contribution_schemes.id

        INNER JOIN members
            ON contribution_obligations.member_id =
               members.id

        WHERE contribution_schemes.organization_id = ?

        AND contribution_obligations.status =
            'payment_submitted'

        ORDER BY contribution_obligations.due_date ASC
    """, (organization_id,))

    submissions = cursor.fetchall()

    connection.close()

    return submissions


# ============================================================
# MARK MISSED OBLIGATIONS
# ============================================================

def mark_missed_obligations():

    connection = get_connection()
    cursor = connection.cursor()

    today = date.today().isoformat()

    cursor.execute("""
        UPDATE contribution_obligations

        SET status = 'missed'

        WHERE due_date < ?

        AND status = 'pending'
    """, (today,))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


# ============================================================
# GET CONTRIBUTION HISTORY
# ============================================================

def get_member_contributions(
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            contributions.*,

            contribution_schemes.name AS scheme_name

        FROM contributions

        INNER JOIN contribution_schemes
            ON contributions.scheme_id =
               contribution_schemes.id

        WHERE contributions.member_id = ?

        ORDER BY contributions.contribution_date DESC
    """, (member_id,))

    contributions = cursor.fetchall()

    connection.close()

    return contributions

# ============================================================
# AUTOMATIC CONTRIBUTION SCHEDULER
# ============================================================

from datetime import date, timedelta


def get_active_schemes():

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes

        WHERE active = 1

        ORDER BY organization_id
    """)

    schemes = cursor.fetchall()

    connection.close()

    return schemes


def get_scheme_members(scheme_id):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            members.id,
            members.full_name,
            members.telegram_id

        FROM members

        INNER JOIN organization_members
            ON members.id =
               organization_members.member_id

        INNER JOIN contribution_schemes
            ON organization_members.organization_id =
               contribution_schemes.organization_id

        WHERE contribution_schemes.id = ?

        ORDER BY members.full_name
    """, (scheme_id,))

    members = cursor.fetchall()

    connection.close()

    return members


def calculate_next_due_date(
    frequency,
    due_day,
    from_date=None
):

    if from_date is None:
        from_date = date.today()

    # --------------------------------------------------------
    # WEEKLY
    # --------------------------------------------------------

    if frequency == "weekly":

        days = [
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
            "Friday",
            "Saturday",
            "Sunday"
        ]

        if due_day not in days:
            return from_date

        target_index = days.index(due_day)

        current_index = from_date.weekday()

        days_until = (
            target_index - current_index
        ) % 7

        # We want the NEXT occurrence.
        if days_until == 0:
            days_until = 7

        return (
            from_date +
            timedelta(days=days_until)
        )

    # --------------------------------------------------------
    # MONTHLY
    # --------------------------------------------------------

    if frequency == "monthly":

        try:
            target_day = int(due_day)
        except:
            return from_date + timedelta(days=30)

        year = from_date.year
        month = from_date.month

        if month == 12:
            year += 1
            month = 1
        else:
            month += 1

        # Handle months that don't have day 29/30/31.
        import calendar

        last_day = calendar.monthrange(
            year,
            month
        )[1]

        target_day = min(
            target_day,
            last_day
        )

        return date(
            year,
            month,
            target_day
        )

    # --------------------------------------------------------
    # ONE-TIME
    # --------------------------------------------------------

    return None


def ensure_future_obligations():

    """
    Makes sure every active contribution scheme
    has the next required obligation for every member.
    """

    schemes = get_active_schemes()

    created_total = 0

    today = date.today()

    for scheme in schemes:

        members = get_scheme_members(
            scheme["id"]
        )

        for member in members:

            # Check if there is already a pending,
            # submitted or future obligation.
            connection = get_connection()
            cursor = connection.cursor()

            cursor.execute("""
                SELECT *
                FROM contribution_obligations

                WHERE member_id = ?

                AND scheme_id = ?

                AND status IN (
                    'pending',
                    'payment_submitted'
                )

                ORDER BY due_date DESC

                LIMIT 1
            """, (
                member["id"],
                scheme["id"]
            ))

            existing = cursor.fetchone()

            connection.close()

            if existing:

                continue

            # Find the next due date.
            due_date = calculate_next_due_date(
                scheme["frequency"],
                scheme["due_day"],
                today
            )

            if not due_date:
                continue

            created = create_obligation(
                member["id"],
                scheme["id"],
                due_date.isoformat(),
                scheme["amount"]
            )

            if created:
                created_total += 1

    return created_total


def get_obligations_due_on(
    target_date
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            contribution_obligations.*,

            contribution_schemes.name
                AS scheme_name,

            contribution_schemes.organization_id,

            members.full_name,

            members.telegram_id

        FROM contribution_obligations

        INNER JOIN contribution_schemes
            ON contribution_obligations.scheme_id =
               contribution_schemes.id

        INNER JOIN members
            ON contribution_obligations.member_id =
               members.id

        WHERE contribution_obligations.due_date = ?

        AND contribution_obligations.status = 'pending'

        ORDER BY members.full_name
    """, (
        target_date.isoformat(),
    ))

    obligations = cursor.fetchall()

    connection.close()

    return obligations


def get_missed_obligations():

    connection = get_connection()
    cursor = connection.cursor()

    today = date.today().isoformat()

    cursor.execute("""
        SELECT
            contribution_obligations.*,

            contribution_schemes.name
                AS scheme_name,

            contribution_schemes.organization_id,

            members.full_name,

            members.telegram_id

        FROM contribution_obligations

        INNER JOIN contribution_schemes
            ON contribution_obligations.scheme_id =
               contribution_schemes.id

        INNER JOIN members
            ON contribution_obligations.member_id =
               members.id

        WHERE contribution_obligations.due_date < ?

        AND contribution_obligations.status = 'missed'

        ORDER BY contribution_obligations.due_date ASC
    """, (today,))

    obligations = cursor.fetchall()

    connection.close()

    return obligations


def get_organization_admins(
    organization_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT
            members.*

        FROM members

        INNER JOIN organizations
            ON members.id =
               organizations.created_by

        WHERE organizations.id = ?
    """, (
        organization_id,
    ))

    admins = cursor.fetchall()

    connection.close()

    return admins


def mark_due_obligations_as_missed():

    connection = get_connection()
    cursor = connection.cursor()

    today = date.today().isoformat()

    cursor.execute("""
        UPDATE contribution_obligations

        SET status = 'missed'

        WHERE due_date < ?

        AND status = 'pending'
    """, (
        today,
    ))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


# ============================================================
# ORGANIZATION SETTINGS
# ============================================================

def rename_organization(
    organization_id,
    new_name
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE organizations

        SET name = ?

        WHERE id = ?
    """, (
        new_name,
        organization_id
    ))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


def update_invite_code(
    organization_id,
    new_invite_code
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        UPDATE organizations

        SET invite_code = ?

        WHERE id = ?
    """, (
        new_invite_code,
        organization_id
    ))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


def get_organization_schemes_all(
    organization_id
):

    """
    Like get_contribution_schemes, but includes inactive
    schemes too — used for the settings management screen
    where an admin needs to see and toggle everything.
    """

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT *
        FROM contribution_schemes

        WHERE organization_id = ?

        ORDER BY id DESC
    """, (organization_id,))

    schemes = cursor.fetchall()

    connection.close()

    return schemes


def toggle_scheme_active(
    scheme_id
):

    """
    Flips a scheme's active flag and returns the new value
    (1 or 0), or None if the scheme doesn't exist.
    """

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        SELECT active
        FROM contribution_schemes
        WHERE id = ?
    """, (scheme_id,))

    row = cursor.fetchone()

    if not row:

        connection.close()
        return None

    new_active = 0 if row["active"] else 1

    cursor.execute("""
        UPDATE contribution_schemes

        SET active = ?

        WHERE id = ?
    """, (
        new_active,
        scheme_id
    ))

    connection.commit()
    connection.close()

    return new_active


def remove_member_from_organization(
    organization_id,
    member_id
):

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        DELETE FROM organization_members

        WHERE organization_id = ?

        AND member_id = ?
    """, (
        organization_id,
        member_id
    ))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated


def delete_organization(
    organization_id
):

    """
    Deletes an organization outright. Foreign keys are
    declared ON DELETE CASCADE for organization_members,
    contribution_schemes (and, from there, contribution_
    obligations and contributions), so this cleans up
    everything that hangs off the organization. Members
    themselves are untouched — they may belong to other
    organizations.
    """

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        DELETE FROM organizations

        WHERE id = ?
    """, (organization_id,))

    updated = cursor.rowcount

    connection.commit()
    connection.close()

    return updated