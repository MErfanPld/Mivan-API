# Manufacturing content import

## 29 December 2026: approved English and Arabic source supplied

The employer has now provided both final PDFs, **MIVAN_Manufacturing_and_Technology_EN(1).pdf** and **MIVAN_Manufacturing_and_Technology_AR(2).pdf**, for Manufacturing & Technology only. The new fixture contains the exact five headings and all 17 paragraphs in each language, normalizing PDF line wraps and Arabic presentation forms without retranslation. The earlier draft fixture remains available for translation review. French and Russian body text is deliberately not published from the old unreviewed translation; the site shows approved English with a localized translation-review note and noindex in those locales.

Dry run, then apply on the server:

    python manage.py publish_mivan_approved_manufacturing
    python manage.py publish_mivan_approved_manufacturing --apply

The command only updates the known staged manufacturing records, checks for intervening editor work, and publishes them atomically. It preserves attached media and unrelated records. A Quality & Certifications page is created as an empty draft only if absent; existing quality content is untouched. Its final content, certificates and real photos/film still require employer files. Each manufacturing section accepts a verified published image or MP4 via the existing media/asset fields. The hero uses exclusively approved page/banner images or page video. No construction claims or certification details are inferred.

Management: Studio > Pages > Manufacturing & Technology; 5 associated Sections. After uploading and publishing genuine media, attach it and publish the relevant page or section through the normal CMS. Avoid re-running the legacy staging command after this publication.

## Earlier historical staging guide
The December 28 Manufacturing & Technology Arabic PDF contains the complete approved source copy; the referenced English PDF was not supplied. All five sections (17 paragraphs, including the final "Proudly made in Oman" line) are recorded in the fixture. Arabic text is unchanged in substance, with PDF presentation forms/line wraps and the displaced word ترسّخ restored. English, French and Russian are draft translations, not employer-supplied or approved translations. Quality & Certifications has no supplied final approved body or certificates; the importer never fabricates them.

Run without arguments for transactional dry-run:

    python manage.py apply_mivan_manufacturing

Stage drafts only:

    python manage.py apply_mivan_manufacturing --apply

After reviewing EN/FR/RU against the employer-approved content, publish the manufacturing text explicitly:

    python manage.py apply_mivan_manufacturing --apply --publish-reviewed-translations

If editors change a staged section, the importer refuses to overwrite it; review/publish that edited section and page through the CMS instead. Existing legacy /factory, /production, /quality and all unrelated records remain unchanged. The importer adds two independent Page records and five technology Section records, with the technology page controlling explicit section ordering. New quality page remains draft. Publish approved section media and certificates through the normal CMS; the frontend only renders actually published media/approved certificate references. No factory photographs, films, lab figures, certificate details or product approvals are inferred.
