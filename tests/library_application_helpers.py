from allfold.persistence.paper_repository import PaperRepository
from allfold.persistence.library_models import PaperMetadata
from allfold.models import ExternalIds
from library_helpers import seed_uncollected_paper
from test_web_app import write_valid_config

FORMAL = '10.5555/decision'


def create_paper(tmp_path, **metadata):
    config, workspace = write_valid_config(tmp_path)
    workspace.mkdir()
    with PaperRepository.create(workspace) as repository:
        paper = seed_uncollected_paper(repository, workspace,
            direct_ids=ExternalIds(doi=FORMAL), metadata=PaperMetadata(title='Saved formal article',
                publication_type='journal', journal='Biometrics', journal_issns=('0006-341X',),
                **metadata))
    return config, workspace, paper


def read_paper(workspace, paper_id):
    with PaperRepository.open(workspace) as repository:
        return repository.get(paper_id)


def retry_qualification(paper):
    collection = paper['collection']
    return dict(collection['retry'], attempt=collection['attempt'])


def download_qualification(download):
    return dict(download['qualification'], attempt=download['attempt'])
