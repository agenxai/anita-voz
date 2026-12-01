"""S3-to-S3 copying and full SHA-256 inventories, not physical volume copying."""
import hashlib
import os
from pathlib import Path
import tempfile

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

COPY_FIELDS=('ContentType','CacheControl','ContentDisposition','ContentEncoding','ContentLanguage','Expires','Metadata')


def client(endpoint,key,secret):
    return boto3.client('s3',endpoint_url=endpoint,aws_access_key_id=key,
        aws_secret_access_key=secret,region_name='auto',config=Config(
            signature_version='s3v4',s3={'addressing_style':'path'},
            connect_timeout=3,read_timeout=15,retries={'total_max_attempts':1},
            request_checksum_calculation='when_required',response_checksum_validation='when_required'))


def metadata(head):
    result={key:head[key] for key in COPY_FIELDS if key in head}
    if 'Expires' in result and hasattr(result['Expires'],'isoformat'):
        result['Expires']=result['Expires'].isoformat()
    return result


def object_hash(s3,bucket,key):
    response=s3.get_object(Bucket=bucket,Key=key)
    digest=hashlib.sha256();size=0
    try:
        while chunk:=response['Body'].read(65536):
            digest.update(chunk);size+=len(chunk)
    finally: response['Body'].close()
    return size,digest.hexdigest()


def inventory(s3,bucket):
    if s3.get_bucket_versioning(Bucket=bucket).get('Status') in ('Enabled','Suspended'):
        raise ValueError('versioned_bucket_requires_separate_migration')
    result={}
    pages=s3.get_paginator('list_objects_v2').paginate(Bucket=bucket,PaginationConfig={'PageSize':128})
    for page in pages:
        for item in page.get('Contents',[]):
            key=item['Key']
            size,digest=object_hash(s3,bucket,key)
            head=s3.head_object(Bucket=bucket,Key=key)
            tags=s3.get_object_tagging(Bucket=bucket,Key=key).get('TagSet',[])
            if size!=item['Size'] or size!=head['ContentLength']:
                raise ValueError('source_changed_during_inventory')
            result[key]={'size':size,'sha256':digest,'metadata':metadata(head),
                'tags':sorted(tags,key=lambda item:(item['Key'],item['Value']))}
    return result


def ensure_bucket(s3,bucket,origin=None):
    try: s3.head_bucket(Bucket=bucket)
    except ClientError as error:
        if error.response['ResponseMetadata']['HTTPStatusCode'] not in (403,404): raise
        s3.create_bucket(Bucket=bucket)
    if origin:
        s3.put_bucket_cors(Bucket=bucket,CORSConfiguration={'CORSRules':[{
            'AllowedOrigins':[origin],'AllowedMethods':['GET','HEAD','PUT'],
            'AllowedHeaders':['content-type','range','x-amz-checksum-sha256','x-amz-content-sha256','x-amz-date','authorization'],
            'ExposeHeaders':['Content-Length','Content-Range','Accept-Ranges','ETag'],'MaxAgeSeconds':300}]})


def copy_verified(source,destination,bucket,*,temporary_directory,require_exact=False):
    """Call only while writers are quiescent. Never deletes source or destination keys."""
    baseline=inventory(source,bucket)
    ensure_bucket(destination,bucket)
    for key,entry in baseline.items():
        fd,path=tempfile.mkstemp(prefix='s3-copy-',dir=temporary_directory)
        try:
            with os.fdopen(fd,'w+b') as file:
                response=source.get_object(Bucket=bucket,Key=key)
                digest=hashlib.sha256();size=0
                try:
                    while block:=response['Body'].read(65536):
                        file.write(block);digest.update(block);size+=len(block)
                finally: response['Body'].close()
                if size!=entry['size'] or digest.hexdigest()!=entry['sha256']:
                    raise ValueError('source_changed_during_copy')
                file.flush();os.fsync(file.fileno());file.seek(0)
                destination.put_object(Bucket=bucket,Key=key,Body=file,ContentLength=size,**entry['metadata'])
            if entry['tags']:
                destination.put_object_tagging(Bucket=bucket,Key=key,Tagging={'TagSet':entry['tags']})
        finally: Path(path).unlink(missing_ok=True)
    after=inventory(destination,bucket)
    if require_exact and set(after)!=set(baseline):
        raise ValueError('destination_extra_objects')
    if any(after.get(key)!=value for key,value in baseline.items()):
        raise ValueError('destination_inventory_mismatch')
    if inventory(source,bucket)!=baseline:
        raise ValueError('source_changed_after_copy')
    return baseline,after
