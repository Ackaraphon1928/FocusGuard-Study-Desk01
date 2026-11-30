from mangum import Mangum

from parentsense_cloud.device.app import create_device_app

handler = Mangum(create_device_app(), lifespan="off")
