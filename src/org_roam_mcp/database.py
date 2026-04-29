"""Database interface for org-roam SQLite database."""

import sqlite3
import os
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple, cast
from dataclasses import dataclass
import logging

logger = logging.getLogger(__name__)


@dataclass
class OrgRoamNode:
    """Represents an org-roam node."""

    id: str
    file: str
    level: int
    pos: int
    todo: Optional[str]
    priority: Optional[str]
    scheduled: Optional[str]
    deadline: Optional[str]
    title: Optional[str]
    properties: Optional[str]
    olp: Optional[str]


@dataclass
class OrgRoamLink:
    """Represents a link between org-roam nodes."""

    pos: int
    source: str
    dest: str
    type: str
    properties: str


@dataclass
class OrgRoamFile:
    """Represents an org-roam file."""

    file: str
    title: Optional[str]
    hash: str
    atime: int
    mtime: int


class OrgRoamDatabase:
    """Interface to org-roam SQLite database."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        tag_filter: Optional[str] = None,
    ):
        """Initialize database connection.

        Args:
            db_path: Path to org-roam.db file. If None, auto-detect.
            tag_filter: If set, every node-returning query is restricted to
                nodes carrying this filetag. Links are restricted to those
                where both endpoints carry the tag.
        """
        self.db_path = db_path or self._find_database()
        self.tag_filter = tag_filter
        self.conn: Optional[sqlite3.Connection] = None
        self._connect()

    def _quoted_tag_filter(self) -> Optional[str]:
        """Return the org-roam-stored representation of `tag_filter` (e.g. '"memento"')."""
        if not self.tag_filter:
            return None
        return f'"{self.tag_filter}"'

    def _tag_exists_clause(self, node_id_expr: str) -> Tuple[str, Tuple[Any, ...]]:
        """Return (sql_fragment, params) restricting `node_id_expr` to filter-tagged nodes.

        Returns ('', ()) when no filter is configured. The fragment begins with
        ' AND ' so callers can append it directly to an existing WHERE clause.
        """
        qt = self._quoted_tag_filter()
        if qt is None:
            return "", ()
        fragment = (
            f" AND EXISTS (SELECT 1 FROM tags _tf "
            f"WHERE _tf.node_id = {node_id_expr} AND _tf.tag = ?)"
        )
        return fragment, (qt,)

    def _find_database(self) -> str:
        """Auto-detect org-roam database location."""
        possible_paths = [
            os.path.expanduser("~/.emacs.d/org-roam.db"),
            os.path.expanduser("~/org-roam.db"),
            os.path.expanduser("~/.config/emacs/org-roam.db"),
            os.path.expanduser("~/Documents/org-roam/org-roam.db"),
        ]

        for path in possible_paths:
            if os.path.exists(path):
                logger.info(f"Found org-roam database at: {path}")
                return path

        raise FileNotFoundError(
            "Could not find org-roam database. Please specify ORG_ROAM_DB_PATH."
        )

    def _connect(self) -> None:
        """Establish database connection."""
        if not os.path.exists(self.db_path):
            raise FileNotFoundError(f"Org-roam database not found at: {self.db_path}")

        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        logger.info(f"Connected to org-roam database: {self.db_path}")

    def close(self) -> None:
        """Close database connection."""
        if self.conn:
            self.conn.close()

    def _clean_path(self, path: Any) -> str:
        """Clean file path by removing quotes if present.

        Args:
            path: File path that may have quotes

        Returns:
            Clean file path without quotes
        """
        if path is None:
            return ""
        return str(path).strip('"')

    def _clean_string(self, value: Any) -> str:
        """Clean string value by removing quotes if present.

        Args:
            value: String value that may have quotes

        Returns:
            Clean string without quotes
        """
        if value is None:
            return ""
        return str(value).strip('"')

    def get_all_nodes(self, limit: Optional[int] = None) -> List[OrgRoamNode]:
        """Get all nodes from the database.

        Args:
            limit: Maximum number of nodes to return

        Returns:
            List of OrgRoamNode objects
        """
        tag_clause, tag_params = self._tag_exists_clause("n.id")
        where = f" WHERE 1=1{tag_clause}" if tag_clause else ""
        query = f"""
        SELECT n.id, n.file, n.level, n.pos, n.todo, n.priority, n.scheduled,
               n.deadline, n.title, n.properties, n.olp
        FROM nodes n
        {where}
        ORDER BY n.title
        """

        if limit:
            query += f" LIMIT {limit}"

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, tag_params)
        rows = cursor.fetchall()

        return [
            OrgRoamNode(
                id=self._clean_string(row["id"]),
                file=self._clean_path(row["file"]),
                level=row["level"],
                pos=row["pos"],
                todo=row["todo"],
                priority=row["priority"],
                scheduled=row["scheduled"],
                deadline=row["deadline"],
                title=self._clean_string(row["title"]),
                properties=row["properties"],
                olp=row["olp"],
            )
            for row in rows
        ]

    def get_node_by_id(self, node_id: str) -> Optional[OrgRoamNode]:
        """Get a specific node by ID.

        Args:
            node_id: The node ID to search for (with or without quotes)

        Returns:
            OrgRoamNode if found, None otherwise
        """
        # Normalize input ID - add quotes if not present, as DB stores quoted IDs
        search_id = node_id if node_id.startswith('"') and node_id.endswith('"') else f'"{node_id}"'

        tag_clause, tag_params = self._tag_exists_clause("n.id")
        query = f"""
        SELECT n.id, n.file, n.level, n.pos, n.todo, n.priority, n.scheduled,
               n.deadline, n.title, n.properties, n.olp
        FROM nodes n
        WHERE n.id = ?{tag_clause}
        """

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, (search_id,) + tag_params)
        row = cursor.fetchone()

        if not row:
            return None

        return OrgRoamNode(
            id=self._clean_string(row["id"]),
            file=self._clean_path(row["file"]),
            level=row["level"],
            pos=row["pos"],
            todo=row["todo"],
            priority=row["priority"],
            scheduled=row["scheduled"],
            deadline=row["deadline"],
            title=self._clean_string(row["title"]),
            properties=row["properties"],
            olp=row["olp"],
        )

    def search_nodes(self, query: str, limit: Optional[int] = None) -> List[OrgRoamNode]:
        """Search nodes by title, aliases, or tags.

        Args:
            query: Search query string
            limit: Maximum number of results

        Returns:
            List of matching OrgRoamNode objects
        """
        tag_clause, tag_params = self._tag_exists_clause("n.id")
        sql_query = f"""
        SELECT DISTINCT n.id, n.file, n.level, n.pos, n.todo, n.priority,
               n.scheduled, n.deadline, n.title, n.properties, n.olp
        FROM nodes n
        LEFT JOIN aliases a ON n.id = a.node_id
        LEFT JOIN tags t ON n.id = t.node_id
        WHERE (n.title LIKE ?
           OR a.alias LIKE ?
           OR t.tag LIKE ?){tag_clause}
        ORDER BY n.title
        """

        if limit:
            sql_query += f" LIMIT {limit}"

        if not self.conn:
            raise RuntimeError("Database connection not established")

        search_pattern = f"%{query}%"
        params = (search_pattern, search_pattern, search_pattern) + tag_params
        cursor = self.conn.execute(sql_query, params)
        rows = cursor.fetchall()

        return [
            OrgRoamNode(
                id=self._clean_string(row["id"]),
                file=self._clean_path(row["file"]),
                level=row["level"],
                pos=row["pos"],
                todo=row["todo"],
                priority=row["priority"],
                scheduled=row["scheduled"],
                deadline=row["deadline"],
                title=self._clean_string(row["title"]),
                properties=row["properties"],
                olp=row["olp"],
            )
            for row in rows
        ]

    def get_backlinks(self, node_id: str) -> List[OrgRoamLink]:
        """Get all links pointing to a specific node.

        Args:
            node_id: The target node ID (with or without quotes)

        Returns:
            List of OrgRoamLink objects
        """
        # Normalize input ID - add quotes if not present, as DB stores quoted IDs
        search_id = node_id if node_id.startswith('"') and node_id.endswith('"') else f'"{node_id}"'

        dest_clause, dest_params = self._tag_exists_clause("l.dest")
        source_clause, source_params = self._tag_exists_clause("l.source")
        query = f"""
        SELECT l.pos, l.source, l.dest, l.type, l.properties
        FROM links l
        WHERE l.dest = ?{dest_clause}{source_clause}
        """

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, (search_id,) + dest_params + source_params)
        rows = cursor.fetchall()

        return [
            OrgRoamLink(
                pos=row["pos"],
                source=row["source"],
                dest=row["dest"],
                type=row["type"],
                properties=row["properties"],
            )
            for row in rows
        ]

    def get_forward_links(self, node_id: str) -> List[OrgRoamLink]:
        """Get all links from a specific node.

        Args:
            node_id: The source node ID (with or without quotes)

        Returns:
            List of OrgRoamLink objects
        """
        # Normalize input ID - add quotes if not present, as DB stores quoted IDs
        search_id = node_id if node_id.startswith('"') and node_id.endswith('"') else f'"{node_id}"'

        source_clause, source_params = self._tag_exists_clause("l.source")
        dest_clause, dest_params = self._tag_exists_clause("l.dest")
        query = f"""
        SELECT l.pos, l.source, l.dest, l.type, l.properties
        FROM links l
        WHERE l.source = ?{source_clause}{dest_clause}
        """

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, (search_id,) + source_params + dest_params)
        rows = cursor.fetchall()

        return [
            OrgRoamLink(
                pos=row["pos"],
                source=row["source"],
                dest=row["dest"],
                type=row["type"],
                properties=row["properties"],
            )
            for row in rows
        ]

    def get_node_tags(self, node_id: str) -> List[str]:
        """Get tags for a specific node.

        Args:
            node_id: The node ID (with or without quotes)

        Returns:
            List of tag strings
        """
        # Normalize input ID - add quotes if not present, as DB stores quoted IDs
        search_id = node_id if node_id.startswith('"') and node_id.endswith('"') else f'"{node_id}"'
        query = "SELECT tag FROM tags WHERE node_id = ?"

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, (search_id,))
        return [row["tag"] for row in cursor.fetchall()]

    def get_node_aliases(self, node_id: str) -> List[str]:
        """Get aliases for a specific node.

        Args:
            node_id: The node ID (with or without quotes)

        Returns:
            List of alias strings
        """
        # Normalize input ID - add quotes if not present, as DB stores quoted IDs
        search_id = node_id if node_id.startswith('"') and node_id.endswith('"') else f'"{node_id}"'
        query = "SELECT alias FROM aliases WHERE node_id = ?"

        if not self.conn:
            raise RuntimeError("Database connection not established")

        cursor = self.conn.execute(query, (search_id,))
        return [row["alias"] for row in cursor.fetchall()]

    def get_all_files(self) -> List[OrgRoamFile]:
        """Get all files from the database.

        Returns:
            List of OrgRoamFile objects
        """
        if not self.conn:
            raise RuntimeError("Database connection not established")

        qt = self._quoted_tag_filter()
        if qt is None:
            query = "SELECT file, title, hash, atime, mtime FROM files ORDER BY file"
            cursor = self.conn.execute(query)
        else:
            query = """
            SELECT DISTINCT f.file, f.title, f.hash, f.atime, f.mtime
            FROM files f
            WHERE EXISTS (
                SELECT 1 FROM nodes n
                JOIN tags t ON n.id = t.node_id
                WHERE n.file = f.file AND t.tag = ?
            )
            ORDER BY f.file
            """
            cursor = self.conn.execute(query, (qt,))
        rows = cursor.fetchall()

        return [
            OrgRoamFile(
                file=row["file"],
                title=row["title"],
                hash=row["hash"],
                atime=row["atime"],
                mtime=row["mtime"],
            )
            for row in rows
        ]

    def get_database_stats(self) -> Dict[str, int]:
        """Get database statistics.

        Returns:
            Dictionary with counts for various entities. When `tag_filter` is
            set, counts are scoped to the filter-tagged subset.
        """
        stats = {}

        if not self.conn:
            raise RuntimeError("Database connection not established")

        qt = self._quoted_tag_filter()
        if qt is None:
            cursor = self.conn.execute("SELECT COUNT(*) as count FROM nodes")
            stats["nodes"] = cursor.fetchone()["count"]
            cursor = self.conn.execute("SELECT COUNT(*) as count FROM files")
            stats["files"] = cursor.fetchone()["count"]
            cursor = self.conn.execute("SELECT COUNT(*) as count FROM links")
            stats["links"] = cursor.fetchone()["count"]
            cursor = self.conn.execute("SELECT COUNT(DISTINCT tag) as count FROM tags")
            stats["unique_tags"] = cursor.fetchone()["count"]
            cursor = self.conn.execute("SELECT COUNT(*) as count FROM aliases")
            stats["aliases"] = cursor.fetchone()["count"]
            return stats

        # Filtered counts: only nodes with the filter tag, and links/aliases
        # belonging to those nodes.
        cursor = self.conn.execute(
            "SELECT COUNT(DISTINCT node_id) as count FROM tags WHERE tag = ?", (qt,)
        )
        stats["nodes"] = cursor.fetchone()["count"]

        cursor = self.conn.execute(
            """
            SELECT COUNT(DISTINCT n.file) as count
            FROM nodes n JOIN tags t ON n.id = t.node_id
            WHERE t.tag = ?
            """,
            (qt,),
        )
        stats["files"] = cursor.fetchone()["count"]

        cursor = self.conn.execute(
            """
            SELECT COUNT(*) as count FROM links l
            WHERE EXISTS (SELECT 1 FROM tags WHERE node_id = l.source AND tag = ?)
              AND EXISTS (SELECT 1 FROM tags WHERE node_id = l.dest AND tag = ?)
            """,
            (qt, qt),
        )
        stats["links"] = cursor.fetchone()["count"]

        cursor = self.conn.execute(
            """
            SELECT COUNT(DISTINCT t2.tag) as count
            FROM tags t1 JOIN tags t2 ON t1.node_id = t2.node_id
            WHERE t1.tag = ?
            """,
            (qt,),
        )
        stats["unique_tags"] = cursor.fetchone()["count"]

        cursor = self.conn.execute(
            """
            SELECT COUNT(*) as count FROM aliases a
            WHERE EXISTS (SELECT 1 FROM tags WHERE node_id = a.node_id AND tag = ?)
            """,
            (qt,),
        )
        stats["aliases"] = cursor.fetchone()["count"]

        return stats

    def refresh_connection(self) -> None:
        """Refresh the database connection to pick up external changes.

        This is useful when the org-roam database is modified externally
        (e.g., by Emacs) and we need to see the latest changes.
        """
        if self.conn:
            self.conn.close()
        self._connect()
        logger.info("Database connection refreshed")

    def sync_db(self, timeout: int = 60) -> bool:
        """Re-index org files into the org-roam SQLite DB via Emacs.

        File-level CRUD bypasses org-roam's own writers, so the sqlite index
        is stale until `org-roam-db-sync` runs inside Emacs. We invoke it
        through `emacsclient` (requires a running Emacs server) and then
        reopen our local connection so subsequent queries see the new rows.

        Returns True when the sync completed; False on any failure
        (emacsclient missing, no server, timeout, eval error). On failure
        the local SQLite connection is still refreshed so callers at least
        see whatever Emacs has already indexed.
        """
        try:
            result = subprocess.run(
                ["emacsclient", "--eval", "(org-roam-db-sync)"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError:
            logger.warning("emacsclient not found; skipping org-roam-db-sync")
            self.refresh_connection()
            return False
        except subprocess.TimeoutExpired:
            logger.warning(f"org-roam-db-sync timed out after {timeout}s")
            self.refresh_connection()
            return False

        if result.returncode != 0:
            logger.warning(
                "emacsclient (org-roam-db-sync) exited %s: %s",
                result.returncode,
                result.stderr.strip() or result.stdout.strip(),
            )
            self.refresh_connection()
            return False

        self.refresh_connection()
        logger.info("org-roam database synced")
        return True
