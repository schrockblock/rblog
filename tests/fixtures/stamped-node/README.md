# Test identity

`identity` is a throwaway Reticulum identity made for the test suite. It has
never been used on any real node or network and must not be. It is
committed, private key included, on purpose: it is not a secret.

`4ab48ab123cc7fc2c1eeccd804cd5bd7.dstamp` is the RNS 1.6 destination stamp
for its `nomadnetwork.node` destination (`4ab48ab123cc7fc2c1eeccd804cd5bd7`).
`tests/rns_harness.py` (`install_stamped_node`) copies the stamp into a
test's temporary Reticulum config and hands back this identity file, so the
tests do not spend about 16 seconds preparing an address each time.
