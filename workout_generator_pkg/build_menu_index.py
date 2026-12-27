"""Warm the local cue cache after library updates with python -m workout_generator_pkg.build_menu_index LIBRARY."""
import argparse

from .interactive_shell import _load_exercise_library_payload
from .menu_similarity import MODEL, REVISION, cues, index_vectors
from .recipe_contracts import library_definitions_by_reference


def encode_local(texts):
    import torch
    from sentence_transformers import SentenceTransformer

    gpu = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    encoder = SentenceTransformer(MODEL, revision=REVISION, local_files_only=True,
                                  device='cuda' if gpu else 'cpu',
                                  model_kwargs={'dtype': 'bfloat16'} if gpu else {})
    vectors = encoder.encode(texts, batch_size=16, convert_to_tensor=True, show_progress_bar=False)
    return torch.nn.functional.normalize(vectors.float()).cpu().numpy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library')
    args = parser.parse_args()
    definitions = library_definitions_by_reference(_load_exercise_library_payload(args.library))
    texts = cues(definitions)
    if texts:
        index_vectors(texts.values(), encode_local)
    print(f'Indexed {len(texts)} of {len(definitions)} exercises with complete setup and execution cues.')


if __name__ == '__main__':
    main()
