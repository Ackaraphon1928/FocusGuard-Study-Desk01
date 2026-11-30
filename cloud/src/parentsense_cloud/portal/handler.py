from mangum import Mangum

from parentsense_cloud.portal.app import create_portal_app

handler = Mangum(create_portal_app(), lifespan="off")
