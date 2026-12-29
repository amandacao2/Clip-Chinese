"""store only words found in clips

Translations move from the preloaded dictionary onto each clip's tokens, and the dictionary,
the HSK word list and the Traditional script preference go away.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29 00:40:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('tokens', sa.Column('definition', sa.Text(), nullable=False, server_default=''))
    _translate_existing_words()

    # "Mark every word up to HSK n as known" wrote thousands of rows in one go, all with the
    # same timestamp. Drop those for words the user has never met in a clip or card; words
    # marked one at a time were always picked from a clip, so they stay.
    op.execute("""
        DELETE FROM vocab v
        WHERE EXISTS (
            SELECT 1 FROM vocab o
            WHERE o.user_id = v.user_id AND o.updated_at = v.updated_at AND o.word <> v.word
          )
          AND NOT EXISTS (
            SELECT 1 FROM tokens t JOIN segments s ON s.id = t.segment_id
            WHERE s.user_id = v.user_id AND t.word = v.word
          )
          AND NOT EXISTS (SELECT 1 FROM cards c WHERE c.user_id = v.user_id AND c.word = v.word)
    """)

    op.drop_column('tokens', 'hsk_level')
    op.drop_table('hsk_words')
    op.drop_table('dictionary_entries')
    op.drop_column('users', 'script_pref')
    op.execute("DROP TYPE script_pref")


def _translate_existing_words() -> None:
    conn = op.get_bind()
    rows = conn.execute(sa.text("SELECT DISTINCT word, pinyin FROM tokens WHERE is_word")).all()
    if not rows:
        return
    # Only databases that already hold clips need this.
    from app.core.config import get_settings
    from app.services.dictionary import Dictionary

    found = Dictionary(get_settings().cedict_path).translate({(w, p) for w, p in rows})
    conn.execute(
        sa.text("UPDATE tokens SET definition = :d WHERE is_word AND word = :w AND pinyin = :p"),
        [{'w': w, 'p': p, 'd': d} for (w, p), d in found.items()],
    )


def downgrade() -> None:
    """Downgrade schema. The dictionary and HSK tables come back empty: re-run the older
    version's seed to fill them."""
    script_pref = sa.Enum('simplified', 'traditional', name='script_pref')
    script_pref.create(op.get_bind())
    op.add_column('users', sa.Column('script_pref', script_pref, nullable=False, server_default='simplified'))
    op.alter_column('users', 'script_pref', server_default=None)
    op.create_table('dictionary_entries',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('simplified', sa.String(length=64), nullable=False),
    sa.Column('traditional', sa.String(length=64), nullable=False),
    sa.Column('pinyin', sa.String(length=255), nullable=False),
    sa.Column('definitions', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_dictionary_entries'))
    )
    op.create_index('ix_dict_simplified', 'dictionary_entries', ['simplified'], unique=False)
    op.create_index('ix_dict_traditional', 'dictionary_entries', ['traditional'], unique=False)
    op.create_table('hsk_words',
    sa.Column('word', sa.String(length=64), nullable=False),
    sa.Column('level', sa.SmallInteger(), nullable=False),
    sa.Column('pinyin', sa.String(length=255), nullable=False),
    sa.PrimaryKeyConstraint('word', name=op.f('pk_hsk_words'))
    )
    op.create_index(op.f('ix_hsk_words_level'), 'hsk_words', ['level'], unique=False)
    op.add_column('tokens', sa.Column('hsk_level', sa.SmallInteger(), nullable=True))
    op.drop_column('tokens', 'definition')
