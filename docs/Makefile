# Build the documentation: make html
SPHINXBUILD ?= python3 -m sphinx
SOURCEDIR   = .
BUILDDIR    = _build

.PHONY: html clean

html:
	# -a rewrites every page: the sidebar is built from the whole toctree,
	# and an incremental build leaves unchanged pages with a stale one.
	$(SPHINXBUILD) -W -a -b html $(SOURCEDIR) $(BUILDDIR)/html

clean:
	rm -rf $(BUILDDIR)
