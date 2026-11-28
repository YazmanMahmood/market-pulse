"""Social intelligence: compliant collection, and honesty about the rest.

What can be collected is decided by `config/social.yaml` and enforced by
`app.catalog.social.assert_collectable` before any connector is built. Most
major platforms prohibit automated collection in their terms; those are
registered as unavailable, the product says so with the reason, and offers a
manual link instead of pretending to watch them.

* `base`       - what a connector is, and the storage limits it cannot exceed.
* `connectors` - YouTube feeds, Mastodon hashtags, web RSS, licensed search.
* `watches`    - turning a business's intelligence configuration into targets.
* `collect`    - running the connectors and recording every outcome.
* `analyse`    - Groq reading collected posts against one business profile.
"""
