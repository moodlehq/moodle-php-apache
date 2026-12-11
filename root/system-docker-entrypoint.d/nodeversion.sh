echo
echo "#######################################"
echo "# moodle-php-apache node setup"
echo "#######################################"
echo "#"
echo "# Setting up Node.js version ${NODE_VERSION:-}"

VERSIONROOT=/usr/local/node${NODE_VERSION:-}
if [ ! -x "${VERSIONROOT}/bin/node" ]; then
    echo "Unsupported NODE_VERSION='${NODE_VERSION:-}': ${VERSIONROOT}/bin/node is missing or not executable" >&2
    exit 1
fi

echo "# Using Node.js from ${VERSIONROOT}"
ln -sfn "${VERSIONROOT}/bin/node" /usr/local/bin/node
ln -sfn "${VERSIONROOT}/bin/npm" /usr/local/bin/npm
ln -sfn "${VERSIONROOT}/bin/npx" /usr/local/bin/npx
export validator="${VERSIONROOT}/lib/node_modules/vnu-jar/build/dist/vnu.jar"
