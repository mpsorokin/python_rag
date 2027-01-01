from app.rag.chunking.base import Chunker, ChunkStrategy
from app.rag.chunking.structure import StructureChunker
from app.rag.chunking.window import FixedChunker, SlidingChunker


def create_chunker(strategy: ChunkStrategy, size: int, overlap: int) -> Chunker:
    match strategy:
        case ChunkStrategy.FIXED:
            return FixedChunker(size)
        case ChunkStrategy.SLIDING:
            return SlidingChunker(size, overlap)
        case ChunkStrategy.STRUCTURE:
            return StructureChunker(size, overlap)
