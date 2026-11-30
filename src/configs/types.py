"""Reusable Pydantic types for Simon's domain and integration schemas."""

from decimal import Decimal
from typing import Annotated

import phonenumbers
from pydantic import (
    AwareDatetime,
    DirectoryPath,
    EmailStr,
    FilePath,
    Field,
    HttpUrl,
    IPvAnyAddress,
    IPvAnyInterface,
    IPvAnyNetwork,
    StringConstraints,
)
from pydantic_extra_types.currency_code import Currency
from pydantic_extra_types.phone_numbers import PhoneNumberValidator

E164PhoneNumber = Annotated[
    str | phonenumbers.PhoneNumber,
    PhoneNumberValidator(default_region="KE", number_format="E164"),
]

Money = Annotated[Decimal, Field(max_digits=18, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]
NonNegativeMoney = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=2)]
Percentage = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]
NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

CurrencyCode = Currency
EmailAddress = EmailStr
AwareDateTime = AwareDatetime
ValidatedHttpUrl = HttpUrl
ExistingFilePath = FilePath
ExistingDirectoryPath = DirectoryPath
IPAddress = IPvAnyAddress
IPNetwork = IPvAnyNetwork
IPInterface = IPvAnyInterface

__all__ = [
    "E164PhoneNumber",
    "Money",
    "PositiveMoney",
    "NonNegativeMoney",
    "Percentage",
    "NonEmptyString",
    "CurrencyCode",
    "EmailAddress",
    "AwareDateTime",
    "ValidatedHttpUrl",
    "ExistingFilePath",
    "ExistingDirectoryPath",
    "IPAddress",
    "IPNetwork",
    "IPInterface",
]
