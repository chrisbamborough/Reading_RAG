import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

import main


class ScanMarkdownFilesTests(unittest.TestCase):
    def test_scan_recurses_and_hashes_content(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "nested").mkdir()
            (root / "day.md").write_text("First entry", encoding="utf-8")
            (root / "nested" / "day.md").write_text("Second entry", encoding="utf-8")
            (root / "ignore.txt").write_text("Ignore me", encoding="utf-8")

            scanned = main.scan_markdown_files(root)

            self.assertEqual(len(scanned), 2)
            self.assertEqual(scanned[0].chunks, ["First entry"])
            self.assertNotEqual(scanned[0].content_hash, scanned[1].content_hash)

    def test_scan_extracts_obsidian_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "Daily"
            folder.mkdir()
            note = folder / "2026-07-18 Reflection.md"
            note.write_text(
                "---\ndate: 2026-07-17\ntags: [reading, reflection]\nbook: Example\n---\n"
                "Connected to [[Books/Example Book|the book]] and #insight.",
                encoding="utf-8",
            )

            scanned = main.scan_markdown_files(root)[0]

            self.assertEqual(scanned.metadata["book"], "Example")
            self.assertEqual(scanned.tags, ["insight", "reading", "reflection"])
            self.assertEqual(scanned.note_date, date(2026, 7, 17))
            self.assertEqual(scanned.obsidian_links, ["Books/Example Book"])
            self.assertEqual(scanned.relative_folder, "Daily")
            self.assertNotIn("tags:", scanned.chunks[0])

    def test_filename_date_is_used_when_frontmatter_has_no_date(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            note = root / "2026-07-18.md"
            note.write_text("Journal entry", encoding="utf-8")

            scanned = main.scan_markdown_files(root)[0]

            self.assertEqual(scanned.note_date, date(2026, 7, 18))


class IncrementalIngestionTests(unittest.IsolatedAsyncioTestCase):
    async def test_ingest_embeds_only_changed_files_and_removes_deleted_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            unchanged = root / "unchanged.md"
            changed = root / "changed.md"
            unchanged.write_text("Same", encoding="utf-8")
            changed.write_text("New content", encoding="utf-8")
            scanned = main.scan_markdown_files(root)
            unchanged_hash = next(
                item.content_hash for item in scanned if item.source_file == str(unchanged)
            )
            applied = []

            with (
                patch.object(main, "READING_NOTES_DIR", str(root)),
                patch.object(
                    main,
                    "get_indexed_file_hashes",
                    return_value={
                        str(unchanged): unchanged_hash,
                        str(changed): "old-hash",
                        str(root / "deleted.md"): "deleted-hash",
                    },
                ),
                patch.object(main, "embed_texts", AsyncMock(return_value=[[0.1]])) as embed,
                patch.object(
                    main,
                    "apply_index_updates",
                    side_effect=lambda changed_files, embeddings, deleted: applied.append(
                        (changed_files, embeddings, deleted)
                    ),
                ),
            ):
                response = await main.ingest()

            embed.assert_awaited_once_with(["New content"])
            self.assertEqual(response.files_indexed, 1)
            self.assertEqual(response.files_unchanged, 1)
            self.assertEqual(response.files_deleted, 1)
            self.assertEqual([item.source_file for item in applied[0][0]], [str(changed)])
            self.assertEqual(applied[0][2], [str(root / "deleted.md")])

    async def test_empty_changed_file_is_recorded_without_embedding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            empty_file = root / "empty.md"
            empty_file.write_text("", encoding="utf-8")

            with (
                patch.object(main, "READING_NOTES_DIR", str(root)),
                patch.object(main, "get_indexed_file_hashes", return_value={}),
                patch.object(main, "embed_texts", AsyncMock()) as embed,
                patch.object(main, "apply_index_updates") as apply_updates,
            ):
                response = await main.ingest()

            embed.assert_not_awaited()
            self.assertEqual(response.files_indexed, 1)
            self.assertEqual(response.chunks_indexed, 0)
            self.assertEqual(apply_updates.call_args.args[1], [[]])


class GenerationPromptTests(unittest.TestCase):
    def test_prompt_requires_australian_english(self):
        prompt = main.build_generation_prompt("Summarise this", ["Reading context"])

        self.assertIn("Write in Australian English", prompt)
        self.assertIn("Australian spelling", prompt)
        self.assertIn("Preserve the original wording", prompt)
        self.assertIn("Reading context", prompt)
        self.assertIn("author's claims", prompt)
        self.assertIn("page number", prompt)
        self.assertIn("source note", prompt)
        self.assertIn("every source", prompt)


class PublishingTests(unittest.TestCase):
    def test_publish_writes_reading_output_without_overwriting(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(main, "READING_OUTPUT_DIR", directory):
                first = main.publish_draft(
                    "Attention / Memory",
                    "Compare these ideas",
                    "A supported synthesis.",
                    ["[[READING JOURNAL/READING_NOTES/Book One]]"],
                )
                second = main.publish_draft(
                    "Attention / Memory",
                    "Compare these ideas",
                    "A second synthesis.",
                    ["[[READING JOURNAL/READING_NOTES/Book One]]"],
                )

            first_content = Path(first).read_text(encoding="utf-8")
            self.assertNotEqual(first, second)
            self.assertIn("generator: ReadingRAG", first_content)
            self.assertIn("## Related reading notes", first_content)
            self.assertIn("[[READING JOURNAL/READING_NOTES/Book One]]", first_content)


if __name__ == "__main__":
    unittest.main()
