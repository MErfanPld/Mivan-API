# Manufacturing content import

The December 28 Manufacturing & Technology Arabic PDF contains the complete approved source copy; the referenced English PDF was not supplied. All five sections (17 paragraphs, including the final "Proudly made in Oman" line) are recorded in the fixture. Arabic text is unchanged in substance, with PDF presentation forms/line wraps and the displaced word ترسّخ restored. English, French and Russian are draft translations, not employer-supplied or approved translations. Quality & Certifications has no supplied final approved body or certificates; the importer never fabricates them.

Run without arguments for transactional dry-run:

    python manage.py apply_mivan_manufacturing

Stage drafts only:

    python manage.py apply_mivan_manufacturing --apply

After reviewing EN/FR/RU against the employer-approved content, publish the manufacturing text explicitly:

    python manage.py apply_mivan_manufacturing --apply --publish-reviewed-translations

If editors change a staged section, the importer refuses to overwrite it; review/publish that edited section and page through the CMS instead. Existing legacy /factory, /production, /quality and all unrelated records remain unchanged. The importer adds two independent Page records and five technology Section records, with the technology page controlling explicit section ordering. New quality page remains draft. Publish approved section media and certificates through the normal CMS; the frontend only renders actually published media/approved certificate references. No factory photographs, films, lab figures, certificate details or product approvals are inferred.
