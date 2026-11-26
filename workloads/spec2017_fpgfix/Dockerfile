# Reuse the exact toolchain from the original BR_LD_overlap profiling run.
# Only the corrected BBV client and its lifetime regression check are rebuilt.
FROM spec2017:ff98248c2dbc
USER root
COPY fingerprint_src /tmp_home/fingerprint_src_fixed/
RUN mkdir /tmp_home/fingerprint_src_fixed/build && \
    cd /tmp_home/fingerprint_src_fixed/build && \
    cmake -DDynamoRIO_DIR=$DYNAMORIO_HOME/cmake .. && \
    make -j2 && \
    cp libfpg.so /tmp_home/libfpg.so
CMD ["/bin/bash"]
