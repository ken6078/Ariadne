FROM ntutselab/nodebb_with_coverage

WORKDIR /usr/src/app

# The upstream image ships a Windows sharp vendor bundle, which crashes the
# Linux container once NodeBB touches image-processing paths. Remove the bad
# bundle and rebuild sharp against linux-x64 during image build.
RUN rm -rf node_modules/sharp/vendor \
    && npm rebuild sharp --unsafe-perm \
    && node -e "require('sharp'); console.log('sharp-ok')"
