use criterion::{black_box, criterion_group, criterion_main, Criterion};
use scholar_text::{chunk_text, ChunkConfig};

fn bench_chunker(c: &mut Criterion) {
    let para = "Distributed consensus protocols such as Raft and Paxos maintain replicated state machines across unreliable networks.\n\n";
    let medium = para.repeat(300);
    let cfg = ChunkConfig::default();

    c.bench_function("chunk_text_medium", |b| {
        b.iter(|| chunk_text(black_box(&medium), black_box(cfg)))
    });
}

criterion_group!(benches, bench_chunker);
criterion_main!(benches);
