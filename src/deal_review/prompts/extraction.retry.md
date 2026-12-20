<!-- prompt: extraction.retry | version: v1 | P2. Extraction, retry mode (A2, answering a `RetryRequest` from A3) -->
<!-- {{...}} marks values the code fills in. Temperature 0; output shape comes from the Pydantic schema. -->

{{P1 header and data boundary}}

Your earlier answer for the terms below failed an automatic check. For each
one you get the reason and, where available, the closest text actually in
the cited chunk. Re-read the document and answer again for these terms only.

{{for each RetryRequest: term key, your previous value_text and quote,
  reason (quote_not_in_chunk | value_not_in_quote | value_mismatch |
  quote_in_other_chunk), closest_text}}

Copy quotes exactly from the document, including punctuation. If the term
is not actually stated, answer "missing"; that is a correct answer, not a
failure.

<document>
{{chunks}}
</document>
